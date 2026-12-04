"""Unified, resumable multi-model Text-to-SQL benchmark runner (Direct, DAIL-SQL, MAC-SQL, GrainSQL).

Supports swapping any OpenAI-compatible base_url, api_key, and model via JSON config or CLI flags.
All outputs are written to D:/Text2SQL/benchmark/runs/<run_name>/ without touching frozen archives.
"""

import argparse
from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait
from contextlib import closing
from copy import deepcopy
from functools import partial
import json
from math import comb
import os
from pathlib import Path
import sqlite3
from statistics import mean, quantiles
import sys
from threading import Event, Lock, local as thread_local
from time import monotonic
from types import ModuleType

BENCH_DIR = Path(__file__).resolve().parent
WORKSPACE = BENCH_DIR.parent
RSI_DIR = WORKSPACE / "RSI" / "services" / "rsi-memory-agent"
DAIL_DIR = WORKSPACE / "DAIL-SQL"
MAC_DIR = WORKSPACE / "MAC-SQL"

# Prepend local workspace runtimes so the script runs cleanly without manual PYTHONPATH setup.
for extra_path in (
    WORKSPACE / "RSI" / ".runtime" / "rsi-memory-python",
    DAIL_DIR / ".runtime" / "python",
    MAC_DIR / "tmp" / "python",
    RSI_DIR,
    BENCH_DIR,
):
    text = str(extra_path)
    if extra_path.exists() and text not in sys.path:
        sys.path.insert(0, text)

os.environ.setdefault("NLTK_DATA", str(DAIL_DIR / ".runtime" / "nltk_data"))
os.environ.setdefault("TIKTOKEN_CACHE_DIR", str(DAIL_DIR / ".runtime" / "tiktoken"))
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

from llm_provider import ModelConfig, ModelRequestCache, OpenAICompatClient

from bird_dev2024_ceiling import score_question
from bird_dev2024_direct_control import direct as direct_generate_one
from bird_dev2024_luna_n4_workflows import Pilot, elapsed
from bird_dev2024_n1_experiment import DB_ROOT, DEV, input_schema, load_questions
from bird_dev2024_stage4_eval import (
    DEFAULT_IDIOM_DIR,
    N4_FLAGS,
    OURS as GRAINSQL_ARMS,
    Journal,
    arm_row,
    stratified_sample,
    token_counts,
    upstream_row,
)

DEFAULT_CONFIG = BENCH_DIR / "model_config.local.json"
DEFAULT_RUNS_DIR = BENCH_DIR / "runs"
DEFAULT_SKILL_RUNTIME = RSI_DIR / "generated" / "stage4" / "train" / "skills.sqlite"
DEFAULT_SKILL_RELEASE = "typed-skills-5051bb3ca4587d98152375f9"
DAIL_CACHE_DIR = DAIL_DIR / ".runtime" / "bird-luna"
DEV500_SCORES = RSI_DIR / "generated" / "stage4" / "dev500_m012" / "scores.jsonl"
ALL_METHODS = ("direct", "dail_sql", "mac_sql", "grainsql")


def mcnemar_p(n01, n10):
    n = n01 + n10
    if n == 0:
        return 1.0
    k = min(n01, n10)
    return min(1.0, 2.0 * sum(comb(n, i) for i in range(k + 1)) / (2 ** n))


def pct_ms(values):
    obs = [v for v in values if v is not None]
    if not obs:
        return None, None
    if len(obs) < 2:
        return round(obs[0], 1), round(obs[0], 1)
    pts = quantiles(obs, n=100, method="inclusive")
    return round(pts[49], 1), round(pts[94], 1)


def read_only_sqlite(db):
    def authorizer(action, *_args):
        return sqlite3.SQLITE_OK if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION) else sqlite3.SQLITE_DENY
    db.execute("PRAGMA query_only = ON")
    db.set_authorizer(authorizer)


def _compat_identity(identity: dict) -> dict:
    """Ignore max-token retry ladder changes when resuming an existing model checkpoint."""
    return {k: v for k, v in identity.items() if k != "budgets"}


class SQLiteKVCheckpoint:
    """Thread-safe resumable SQLite checkpoint keyed by (case_id, phase)."""

    def __init__(self, path: Path, identity: dict, *, allow_identity_switch: bool = False):
        self.path = path
        self.lock = Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS records (case_id TEXT, phase TEXT, payload TEXT, PRIMARY KEY(case_id, phase))"
        )
        self.db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
        saved = self.db.execute("SELECT value FROM meta WHERE key='identity'").fetchone()
        encoded = json.dumps(identity, ensure_ascii=False, sort_keys=True)
        if saved is None:
            with self.db:
                self.db.execute("INSERT INTO meta VALUES ('identity', ?)", (encoded,))
        elif saved[0] != encoded:
            old_obj = json.loads(saved[0])
            if _compat_identity(old_obj) != _compat_identity(identity):
                if not allow_identity_switch:
                    raise ValueError(
                        f"Checkpoint {path} belongs to a different model/config identity. "
                        "Use a new --run-name for a different model or configuration "
                        "(or pass --allow-endpoint-switch if intentionally resuming on a mirror endpoint)."
                    )
                print(
                    f"[checkpoint] updating {path.name} identity: "
                    f"{old_obj.get('base_url')} ({old_obj.get('model')}) -> "
                    f"{identity.get('base_url')} ({identity.get('model')})",
                    flush=True,
                )
            with self.db:
                self.db.execute("UPDATE meta SET value=? WHERE key='identity'", (encoded,))

    def get(self, case_id, phase):
        with self.lock:
            row = self.db.execute(
                "SELECT payload FROM records WHERE case_id=? AND phase=?", (case_id, phase)
            ).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, case_id, phase, obj):
        with self.lock, self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO records VALUES (?, ?, ?)",
                (case_id, phase, json.dumps(obj, ensure_ascii=False)),
            )

    def all(self, phase):
        with self.lock:
            return {
                cid: json.loads(raw)
                for cid, raw in self.db.execute(
                    "SELECT case_id, payload FROM records WHERE phase=? ORDER BY case_id", (phase,)
                )
            }

    def close(self):
        self.db.close()


# ---------------------------------------------------------------------------
# Method 1: Direct Baseline
# ---------------------------------------------------------------------------
def run_direct(questions, client: OpenAICompatClient, run_dir: Path, workers: int):
    out_dir = run_dir / "direct"
    ckpt = SQLiteKVCheckpoint(out_dir / "checkpoint.sqlite", {"method": "direct", **client.config.public_identity()})
    schemas = {db: input_schema(db) for db in sorted({q["db_id"] for q in questions.values()})}
    done = ckpt.all("score")
    pending = [cid for cid in sorted(questions) if cid not in done]
    print(f"[direct] total={len(questions)} done={len(done)} pending={len(pending)}", flush=True)
    if not pending:
        ckpt.close()
        return

    stop = Event()
    gen_fn = partial(client.generate_rsi, stop=stop)

    def worker(cid):
        q = questions[cid]
        started = monotonic()
        res = direct_generate_one(client.config.api_key, q, schemas[q["db_id"]], generate=lambda k, p, qu, sc: gen_fn(k, p, qu, sc, None))
        elapsed_ms = round((monotonic() - started) * 1000)
        attempts = res.get("generation_attempts") or []
        if attempts and attempts[-1].get("status") != "response":
            return cid, None, f"provider_error:{attempts[-1].get('status')}:{attempts[-1].get('http_status')}"
        usage = res.get("usage") or {}
        sql_map = {"direct": res["sql"]} if res.get("status") == "done" and res.get("sql") else {}
        _, score = score_question((cid, q["db_id"], q["difficulty"], q["SQL"], sql_map, {}, False))
        return cid, {
            "case_id": cid,
            "db_id": q["db_id"],
            "difficulty": q["difficulty"],
            "sql": res.get("sql"),
            "status": res.get("status"),
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "elapsed_ms": elapsed_ms,
            "score": score,
            "ex": score["candidates"].get("direct", {}).get("ex", 0),
        }, None

    failed = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(worker, cid): cid for cid in pending}
        for idx, fut in enumerate(as_completed(futs), 1):
            cid, rec, err = fut.result()
            if err is not None:
                failed += 1
                print(f"[direct] {cid} retryable ({err}) — not checkpointed", flush=True)
                continue
            ckpt.put(cid, "score", rec)
            if idx % 20 == 0 or idx == len(pending):
                print(f"[direct] {len(done) + idx - failed}/{len(questions)} ({cid} ex={rec['ex']})", flush=True)
    ckpt.close()
    if failed:
        raise RuntimeError(f"[direct] {failed} case(s) paused due to provider errors; re-run with same --run-name to resume.")


# ---------------------------------------------------------------------------
# Method 2: DAIL-SQL (Initial 1-stage & Final 2-stage)
# ---------------------------------------------------------------------------
def _find_dail_caches():
    links = sorted(DAIL_CACHE_DIR.glob("links-*.json"))
    vecs = sorted(DAIL_CACHE_DIR.glob("mpnet-*.npy"))
    if not links or not vecs:
        raise FileNotFoundError(
            f"Expected precomputed DAIL-SQL caches (links-*.json and mpnet-*.npy) in {DAIL_CACHE_DIR}. "
            "Run D:/Text2SQL/DAIL-SQL/bird_luna.py --prepare-only once to generate them."
        )
    return links[0], vecs[0]


def run_dail_sql(questions, client: OpenAICompatClient, run_dir: Path, workers: int):
    if str(DAIL_DIR) not in sys.path:
        sys.path.insert(0, str(DAIL_DIR))
    import numpy as np
    import tiktoken
    import bird_luna as dail
    from prompt.ExampleSelectorTemplate import (
        EuclideanDistanceQuestionMaskPreSkeletonSimilarThresholdSelector as StructureSelector,
        EuclideanDistanceQuestionMaskSelector as MaskSelector,
    )
    from utils.utils import sql2skeleton

    out_dir = run_dir / "dail_sql"
    ckpt = SQLiteKVCheckpoint(out_dir / "checkpoint.sqlite", {"method": "dail_sql", **client.config.public_identity()})
    done = ckpt.all("score")
    pending = [cid for cid in sorted(questions) if cid not in done]
    print(f"[dail_sql] total={len(questions)} done={len(done)} pending={len(pending)}", flush=True)
    if not pending:
        ckpt.close()
        return

    link_path, vec_path = _find_dail_caches()
    train_raw = json.loads((DAIL_DIR / "dataset" / "bird" / "train" / "train.json").read_text(encoding="utf-8"))
    train_tables = json.loads((DAIL_DIR / "dataset" / "bird" / "train" / "train_tables.json").read_text(encoding="utf-8"))
    dev_tables = json.loads((DEV.parent / "dev_tables.json").read_text(encoding="utf-8"))
    schemas = {r["db_id"]: r for r in train_tables + dev_tables}

    cache = json.loads(link_path.read_text(encoding="utf-8"))
    linked, masks = cache["links"], cache["masks"]
    vectors = np.load(vec_path, allow_pickle=False)
    train = linked[: len(train_raw)]
    for row in train:
        row["pre_skeleton"] = sql2skeleton(row["query"], schemas[row["db_id"]])
    targets = {row["id"]: row for row in linked[len(train_raw) :]}
    lookup = dail.Lookup(dict(zip(masks[len(train_raw) :], vectors[len(train_raw) :])))
    masked_selector = dail.selector(MaskSelector, train, vectors[: len(train_raw)], lookup)
    structure_selector = dail.selector(StructureSelector, train, vectors[: len(train_raw)], lookup)
    tokenizer = tiktoken.get_encoding("cl100k_base")
    stop = Event()

    def call_dail(prompt):
        messages = [
            {"role": "system", "content": dail.SYSTEM},
            {"role": "user", "content": prompt},
        ]
        started = monotonic()
        reply = client.complete_messages(messages, stop=stop)
        elapsed_ms = round((monotonic() - started) * 1000)
        if reply.get("status") != "response":
            raise RuntimeError(f"DAIL-SQL provider failed: {reply.get('status')} {reply.get('http_status')}")
        content = reply.get("content") or ""
        return {
            "model": reply.get("reported_model"),
            "finish_reason": reply.get("finish_reason"),
            "usage": reply.get("usage"),
            "elapsed_ms": elapsed_ms,
            "sql": dail.parse_sql(content) if reply.get("finish_reason") == "stop" else None,
        }

    def worker(cid):
        q = questions[cid]
        target = targets[cid]
        initial = ckpt.get(cid, "initial")
        if initial is None:
            prompt, examples = dail.build_prompt(target, masked_selector.get_examples(target, 700), tokenizer)
            initial = {**call_dail(prompt), "examples": examples}
            ckpt.put(cid, "initial", initial)
        final = ckpt.get(cid, "final")
        if final is None:
            skeleton, parser_mode = (
                dail.generated_skeleton(initial["sql"], schemas[q["db_id"]])
                if initial.get("sql")
                else (None, "no_initial_sql")
            )
            if skeleton:
                second = {**target, "pre_skeleton": skeleton}
                selected = structure_selector.get_examples(second, 700)
                selector_name = "EUCDISMASKPRESKLSIMTHR"
            else:
                second = target
                selected = masked_selector.get_examples(target, 700)
                selector_name = f"EUCDISQUESTIONMASK_fallback_{parser_mode}"
            prompt, examples = dail.build_prompt(second, selected, tokenizer)
            final = {**call_dail(prompt), "examples": examples, "selector": selector_name, "skeleton_parser": parser_mode}
            ckpt.put(cid, "final", final)
        sql_map = {p: r["sql"] for p, r in (("initial", initial), ("final", final)) if r.get("sql")}
        _, score = score_question((cid, q["db_id"], q["difficulty"], q["SQL"], sql_map, {}, False))
        u1, u2 = initial.get("usage") or {}, final.get("usage") or {}
        rec = {
            "case_id": cid,
            "db_id": q["db_id"],
            "difficulty": q["difficulty"],
            "initial_sql": initial.get("sql"),
            "final_sql": final.get("sql"),
            "initial_ex": score["candidates"].get("initial", {}).get("ex", 0),
            "final_ex": score["candidates"].get("final", {}).get("ex", 0),
            "initial_prompt_tokens": u1.get("prompt_tokens"),
            "initial_completion_tokens": u1.get("completion_tokens"),
            "total_prompt_tokens": (u1.get("prompt_tokens") or 0) + (u2.get("prompt_tokens") or 0),
            "total_completion_tokens": (u1.get("completion_tokens") or 0) + (u2.get("completion_tokens") or 0),
            "elapsed_ms": (initial.get("elapsed_ms") or 0) + (final.get("elapsed_ms") or 0),
            "score": score,
        }
        ckpt.put(cid, "score", rec)
        return cid, rec

    failed = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(worker, cid): cid for cid in pending}
        for idx, fut in enumerate(as_completed(futs), 1):
            cid = futs[fut]
            try:
                cid, rec = fut.result()
            except RuntimeError as err:
                failed += 1
                print(f"[dail_sql] {cid} retryable ({err}) — not checkpointed", flush=True)
                continue
            if idx % 20 == 0 or idx == len(pending):
                print(f"[dail_sql] {len(done) + idx - failed}/{len(questions)} ({cid} {rec['initial_ex']}->{rec['final_ex']})", flush=True)
    ckpt.close()
    if failed:
        raise RuntimeError(f"[dail_sql] {failed} case(s) paused due to provider errors; re-run with same --run-name to resume.")


# ---------------------------------------------------------------------------
# Method 3: MAC-SQL (Selector + Decomposer + Read-Only Refiner)
# ---------------------------------------------------------------------------
def _run_sliding_pool(pool, items, submit_fn, stop_event, max_inflight, on_result):
    """Keep up to max_inflight tasks running smoothly without queuing everything up front."""
    it = iter(items)
    inflight = {}
    while len(inflight) < max_inflight and not stop_event.is_set():
        try:
            item = next(it)
        except StopIteration:
            break
        inflight[submit_fn(pool, item)] = item
    while inflight:
        done_futs, _ = wait(inflight.keys(), return_when=FIRST_COMPLETED)
        for fut in done_futs:
            item = inflight.pop(fut)
            on_result(item, fut)
        while len(inflight) < max_inflight and not stop_event.is_set():
            try:
                item = next(it)
            except StopIteration:
                break
            inflight[submit_fn(pool, item)] = item


def run_mac_sql(questions, client: OpenAICompatClient, run_dir: Path, workers: int, *, allow_identity_switch: bool = False):
    if str(MAC_DIR) not in sys.path:
        sys.path.insert(0, str(MAC_DIR))
    ctx = thread_local()
    stop = Event()

    def safe_call_llm(prompt, **_kwargs):
        stage = (
            "Selector"
            if prompt.lstrip().startswith("As an experienced and professional database administrator")
            else "Decomposer"
            if not any(call["stage"] == "Decomposer" for call in ctx.calls)
            else "Refiner"
        )
        reply = client.complete_messages([{"role": "user", "content": prompt}], stop=stop)
        ctx.calls.append({
            "stage": stage,
            **{k: v for k, v in reply.items() if k != "content"},
        })
        if reply.get("status") == "response" and reply.get("finish_reason") == "stop" and reply.get("content"):
            return reply["content"]
        detail = f"{reply.get('status')} http={reply.get('http_status')} code={reply.get('provider_code')} msg={reply.get('provider_message')}"
        raise RuntimeError(f"MAC-SQL LLM call failed in {stage}: {detail}")

    api_mod = ModuleType("core.api")
    api_mod.init_log_path = lambda _path: None
    api_mod.safe_call_llm = safe_call_llm
    sys.modules["core.api"] = api_mod
    from core import agents, chat_manager
    from core.const import SYSTEM_NAME

    class BatchManager(chat_manager.ChatManager):
        def ping_network(self):
            pass

    class ReadOnlyRefiner(agents.Refiner):
        def _execute_sql(self, sql, db_id):
            ctx.checks += 1
            deadline = monotonic() + 30
            path = DB_ROOT / db_id / f"{db_id}.sqlite"
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
                read_only_sqlite(db)
                db.text_factory = lambda val: val.decode(errors="ignore")
                db.set_progress_handler(lambda: int(monotonic() >= deadline), 1000)
                try:
                    data = db.execute(sql).fetchmany(5)
                except sqlite3.Error as err:
                    return {"sql": sql, "sqlite_error": str(err), "exception_class": str(type(err))}
            return {"sql": sql, "data": data, "sqlite_error": "", "exception_class": ""}

    out_dir = run_dir / "mac_sql"
    ckpt = SQLiteKVCheckpoint(
        out_dir / "checkpoint.sqlite",
        {"method": "mac_sql", **client.config.public_identity()},
        allow_identity_switch=allow_identity_switch,
    )
    done = ckpt.all("score")
    pending = [cid for cid in sorted(questions) if cid not in done]
    print(f"[mac_sql] total={len(questions)} done={len(done)} pending={len(pending)}", flush=True)
    if not pending:
        ckpt.close()
        return

    tables_json = str(DEV.parent / "dev_tables.json")

    def worker(cid):
        q = questions[cid]
        ctx.calls = []
        ctx.checks = 0
        if not hasattr(ctx, "manager"):
            ctx.manager = BatchManager(str(DB_ROOT), tables_json, "", client.config.model, "bird", lazy=True)
            ctx.manager.chat_group[-1] = ReadOnlyRefiner(str(DB_ROOT), "bird")
        msg = {
            "idx": q["question_id"],
            "db_id": q["db_id"],
            "query": q["question"],
            "evidence": q.get("evidence") or "",
            "extracted_schema": {},
            "send_to": SYSTEM_NAME,
        }
        started = monotonic()
        err = None
        try:
            ctx.manager.start(msg)
        except RuntimeError as failure:
            err = str(failure)
        elapsed_ms = round((monotonic() - started) * 1000)
        if err is not None:
            return cid, None, err
        pred = msg.get("pred")
        sql = pred if pred and not str(pred).startswith("error:") else ""
        _, score = score_question((cid, q["db_id"], q["difficulty"], q["SQL"], {"mac_sql": sql} if sql else {}, {}, False))
        pt = sum((c.get("usage") or {}).get("prompt_tokens") or 0 for c in ctx.calls)
        ct = sum((c.get("usage") or {}).get("completion_tokens") or 0 for c in ctx.calls)
        rec = {
            "case_id": cid,
            "db_id": q["db_id"],
            "difficulty": q["difficulty"],
            "sql": sql or None,
            "error": err,
            "calls": ctx.calls,
            "num_calls": len(ctx.calls),
            "prompt_tokens": pt,
            "completion_tokens": ct,
            "elapsed_ms": elapsed_ms,
            "refiner_checks": ctx.checks,
            "refiner_modified": bool(msg.get("fixed")),
            "score": score,
            "ex": score["candidates"].get("mac_sql", {}).get("ex", 0),
        }
        ckpt.put(cid, "score", rec)
        return cid, rec, None

    failed = 0
    done_now = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        def _on_mac(_cid, fut):
            nonlocal failed, done_now
            cid, rec, err = fut.result()
            if err is not None:
                failed += 1
                print(f"[mac_sql] {cid} retryable ({err}) — not checkpointed", flush=True)
                return
            done_now += 1
            total_done = len(done) + done_now
            if total_done % 5 == 0 or total_done == len(questions):
                print(f"[mac_sql] {total_done}/{len(questions)} ({cid} ex={rec['ex']})", flush=True)

        _run_sliding_pool(pool, pending, lambda p, c: p.submit(worker, c), stop, workers, _on_mac)
    ckpt.close()
    if failed or stop.is_set():
        raise RuntimeError(f"[mac_sql] paused after provider error (failed={failed}); re-run with same --run-name to resume.")


# ---------------------------------------------------------------------------
# Method 4: GrainSQL (Full + optional ablation arms, with de-anchored execution repair)
# ---------------------------------------------------------------------------
def run_grainsql(
    questions, client: OpenAICompatClient, run_dir: Path, workers: int,
    *, selected_arms=("ours_full",), execution_repair=True, allow_identity_switch=False,
):
    from n3_idiom_retrieval import IdiomIndex

    out_dir = run_dir / "grainsql"
    all_questions = load_questions()
    dev_databases = {q["db_id"] for q in all_questions.values()}
    idiom_index = IdiomIndex(DEFAULT_IDIOM_DIR, dev_databases=dev_databases)
    databases = sorted({q["db_id"] for q in questions.values()})

    base_id = {
        "method": "grainsql",
        "model_config": client.config.public_identity(),
        "databases": databases,
        "selected_count": len(questions),
        "execution_repair": execution_repair,
    }
    upstream = Journal(out_dir / "upstream.jsonl", {**base_id, "stage": "upstream"}, allow_identity_switch=allow_identity_switch)
    arms_journal = Journal(out_dir / "arms.jsonl", {**base_id, "stage": "arms", "arms": list(selected_arms)}, allow_identity_switch=allow_identity_switch)
    scores_journal = Journal(out_dir / "scores.jsonl", {**base_id, "stage": "scores", "arms": list(selected_arms)}, allow_identity_switch=allow_identity_switch)
    crn_cache = ModelRequestCache(out_dir / "n4_crn_cache.jsonl", client.config)

    stop = Event()
    gen_fn = partial(client.generate_rsi, stop=stop)

    up_pilot = Pilot(client.config.api_key)
    up_pilot.generate = gen_fn
    for db_id in databases:
        up_pilot.ensure_database(db_id)

    pending_up = [cid for cid in sorted(questions) if (cid, "upstream") not in upstream.rows]
    print(f"[grainsql] upstream total={len(questions)} done={len(upstream.rows)} pending={len(pending_up)}", flush=True)
    if pending_up:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            def _on_up(_cid, fut):
                row = fut.result()
                upstream.add(row)
                if row.get("retryable"):
                    print(f"[grainsql] upstream {row['case_id']} retryable: {row.get('error')}", flush=True)
                elif len(upstream.rows) % 5 == 0 or len(upstream.rows) == len(questions):
                    print(f"[grainsql] upstream {len(upstream.rows)}/{len(questions)}", flush=True)

            _run_sliding_pool(
                pool, pending_up,
                lambda p, c: p.submit(upstream_row, c, questions[c], up_pilot),
                stop, workers, _on_up,
            )
        if stop.is_set():
            raise RuntimeError("[grainsql] upstream paused due to provider error; re-run with same --run-name to resume.")

    pilots = {}
    for arm in selected_arms:
        spec = GRAINSQL_ARMS[arm]
        p = Pilot(
            client.config.api_key,
            skill_runtime=DEFAULT_SKILL_RUNTIME,
            skill_release=DEFAULT_SKILL_RELEASE,
            use_skills=spec.use_skills,
            verify_contract=spec.verify_contract,
            contract_policy="retry_then_deliver",
            idiom_index=idiom_index if spec.use_skills else None,
            execution_repair=execution_repair,
            completeness_gate=True,
            n1_invalid_fallback=True,
        )
        p.snapshots, p.schemas = up_pilot.snapshots, up_pilot.schemas
        p.generate = crn_cache.wrap(gen_fn)
        pilots[arm] = p

    work = [
        (cid, arm)
        for cid in sorted(questions)
        if (cid, "upstream") in upstream.rows
        for arm in selected_arms
        if (cid, arm) not in arms_journal.rows
    ]
    print(f"[grainsql] arms={list(selected_arms)} pending={len(work)}", flush=True)
    if work:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            def _on_arm(_pair, fut):
                row = fut.result()
                arms_journal.add(row)
                if row.get("retryable"):
                    print(f"[grainsql] arm {row['case_id']} {row['stage']} retryable: {row.get('error')}", flush=True)
                elif len(arms_journal.rows) % 5 == 0 or len(arms_journal.rows) == len(work):
                    print(f"[grainsql] arms completed={len(arms_journal.rows)}/{len(questions) * len(selected_arms)}", flush=True)

            _run_sliding_pool(
                pool, work,
                lambda p, pair: p.submit(arm_row, pair[0], questions[pair[0]], pair[1], pilots[pair[1]], upstream.rows[(pair[0], "upstream")], crn_cache),
                stop, workers, _on_arm,
            )
        if stop.is_set():
            raise RuntimeError("[grainsql] arms paused due to provider error; re-run with same --run-name to resume.")

    to_score = []
    for cid in sorted(questions):
        if (cid, "score") in scores_journal.rows:
            continue
        if all((cid, arm) in arms_journal.rows for arm in selected_arms):
            sql_map = {arm: arms_journal.rows[(cid, arm)]["sql"] for arm in selected_arms if arms_journal.rows[(cid, arm)].get("sql")}
            q = questions[cid]
            to_score.append((cid, q["db_id"], q["difficulty"], q["SQL"], sql_map, {}, False))

    print(f"[grainsql] scoring pending={len(to_score)}", flush=True)
    if to_score:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for idx, (cid, res) in enumerate(pool.map(score_question, to_score), 1):
                scores_journal.add({"case_id": cid, "stage": "score", **res})
                if idx % 50 == 0 or idx == len(to_score):
                    print(f"[grainsql] scored {len(scores_journal.rows)}/{len(questions)}", flush=True)


# ---------------------------------------------------------------------------
# Unified Cross-Method Summary (EX, McNemar p, Tokens, Latency)
# ---------------------------------------------------------------------------
def build_comparison(questions, run_dir: Path, config: ModelConfig):
    dev500_ids = (
        {json.loads(l)["case_id"] for l in DEV500_SCORES.read_text(encoding="utf-8").splitlines()[1:]}
        if DEV500_SCORES.exists()
        else set()
    )
    methods_data = {}

    # 1. Direct
    p = run_dir / "direct" / "checkpoint.sqlite"
    if p.exists():
        with closing(sqlite3.connect(str(p))) as db:
            rows = {cid: json.loads(raw) for cid, raw in db.execute("SELECT case_id, payload FROM records WHERE phase='score'")}
        methods_data["direct"] = {
            cid: {
                "ex": r["ex"], "gold_error": bool((r.get("score") or {}).get("gold_error")),
                "prompt_tokens": r.get("prompt_tokens"), "completion_tokens": r.get("completion_tokens"),
                "elapsed_ms": r.get("elapsed_ms"),
            }
            for cid, r in rows.items()
        }

    # 2. DAIL-SQL
    p = run_dir / "dail_sql" / "checkpoint.sqlite"
    if p.exists():
        with closing(sqlite3.connect(str(p))) as db:
            rows = {cid: json.loads(raw) for cid, raw in db.execute("SELECT case_id, payload FROM records WHERE phase='score'")}
        methods_data["dail_initial"] = {
            cid: {
                "ex": r["initial_ex"], "gold_error": bool((r.get("score") or {}).get("gold_error")),
                "prompt_tokens": r.get("initial_prompt_tokens"), "completion_tokens": r.get("initial_completion_tokens"),
                "elapsed_ms": None,
            }
            for cid, r in rows.items()
        }
        methods_data["dail_final"] = {
            cid: {
                "ex": r["final_ex"], "gold_error": bool((r.get("score") or {}).get("gold_error")),
                "prompt_tokens": r.get("total_prompt_tokens"), "completion_tokens": r.get("total_completion_tokens"),
                "elapsed_ms": r.get("elapsed_ms"),
            }
            for cid, r in rows.items()
        }

    # 3. MAC-SQL
    p = run_dir / "mac_sql" / "checkpoint.sqlite"
    if p.exists():
        with closing(sqlite3.connect(str(p))) as db:
            rows = {cid: json.loads(raw) for cid, raw in db.execute("SELECT case_id, payload FROM records WHERE phase='score'")}
        methods_data["mac_sql"] = {
            cid: {
                "ex": r["ex"], "gold_error": bool((r.get("score") or {}).get("gold_error")),
                "prompt_tokens": r.get("prompt_tokens"), "completion_tokens": r.get("completion_tokens"),
                "elapsed_ms": r.get("elapsed_ms"),
            }
            for cid, r in rows.items()
        }

    # 4. GrainSQL
    gs_scores_path = run_dir / "grainsql" / "scores.jsonl"
    gs_arms_path = run_dir / "grainsql" / "arms.jsonl"
    if gs_scores_path.exists() and gs_arms_path.exists():
        sc_rows = {json.loads(l)["case_id"]: json.loads(l) for l in gs_scores_path.read_text(encoding="utf-8").splitlines()[1:]}
        arm_rows = {}
        seen_arms = set()
        for l in gs_arms_path.read_text(encoding="utf-8").splitlines()[1:]:
            r = json.loads(l)
            if r.get("retryable"):
                continue
            arm_rows[(r["case_id"], r["stage"])] = r
            seen_arms.add(r["stage"])
        for arm in sorted(seen_arms):
            label = f"grainsql_{arm.replace('ours_', '')}"
            methods_data[label] = {
                cid: {
                    "ex": 1 if sc_rows[cid]["candidates"].get(arm, {}).get("ex") else 0,
                    "gold_error": bool(sc_rows[cid].get("gold_error")),
                    "prompt_tokens": arm_rows.get((cid, arm), {}).get("prompt_tokens"),
                    "completion_tokens": arm_rows.get((cid, arm), {}).get("completion_tokens"),
                    "elapsed_ms": arm_rows.get((cid, arm), {}).get("elapsed_ms"),
                }
                for cid in sc_rows
                if (cid, arm) in arm_rows
            }

    if not methods_data:
        print("No completed method results found to summarize.", flush=True)
        return

    anchor = "grainsql_full" if "grainsql_full" in methods_data else next(iter(methods_data))
    common_ids = sorted(set.intersection(*(set(m) for m in methods_data.values())))
    scorable = [cid for cid in common_ids if not any(methods_data[m][cid]["gold_error"] for m in methods_data)]
    unseen = [cid for cid in scorable if cid not in dev500_ids]

    def summarize_set(cids):
        out = {"scorable": len(cids), "methods": {}}
        for m, rows in methods_data.items():
            corr = sum(rows[c]["ex"] for c in cids)
            pts = [rows[c]["prompt_tokens"] for c in cids if rows[c]["prompt_tokens"] is not None]
            cts = [rows[c]["completion_tokens"] for c in cids if rows[c]["completion_tokens"] is not None]
            p50, p95 = pct_ms([rows[c]["elapsed_ms"] for c in cids])
            entry = {
                "correct": corr,
                "ex": round(100.0 * corr / len(cids), 2) if cids else None,
                "avg_prompt_tokens": round(mean(pts), 1) if pts else None,
                "avg_completion_tokens": round(mean(cts), 1) if cts else None,
                "p50_ms": p50,
                "p95_ms": p95,
            }
            if m != anchor and anchor in methods_data:
                n01 = sum(1 for c in cids if rows[c]["ex"] == 0 and methods_data[anchor][c]["ex"] == 1)
                n10 = sum(1 for c in cids if rows[c]["ex"] == 1 and methods_data[anchor][c]["ex"] == 0)
                entry["vs_anchor"] = {"gain": n01, "loss": n10, "net": n01 - n10, "p": mcnemar_p(n01, n10)}
            out["methods"][m] = entry
        return out

    report = {
        "config": config.public_identity(),
        "anchor": anchor,
        "common_completed": len(common_ids),
        "overall": summarize_set(scorable),
        "unseen": summarize_set(unseen),
        "by_difficulty": {
            diff: summarize_set([c for c in scorable if questions[c]["difficulty"] == diff])
            for diff in ("simple", "moderate", "challenging")
        },
    }
    (run_dir / "comparison.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    lines = [
        f"# Cross-Model Comparison: `{config.model}` ({config.name})",
        "",
        f"- Endpoint: `{config.chat_url}`",
        f"- Common completed cases: **{len(common_ids)}** (scorable: **{len(scorable)}**, unseen: **{len(unseen)}**)",
        "",
        f"## Overall ({len(scorable)} scorable)",
        "",
        f"| Method | Correct | EX | vs `{anchor}` (0→1 / 1→0 / Net / Exact p) | Avg Prompt | Avg Comp. | p50 s |",
        "|---|---:|---:|---|---:|---:|---:|",
    ]
    for m, e in report["overall"]["methods"].items():
        vs = "—" if "vs_anchor" not in e else f"{e['vs_anchor']['gain']}/{e['vs_anchor']['loss']} ({e['vs_anchor']['net']:+d}, p={e['vs_anchor']['p']:.4g})"
        p50s = "—" if e["p50_ms"] is None else f"{e['p50_ms'] / 1000:.2f}"
        pt = "—" if e["avg_prompt_tokens"] is None else f"{e['avg_prompt_tokens']:.0f}"
        ct = "—" if e["avg_completion_tokens"] is None else f"{e['avg_completion_tokens']:.0f}"
        lines.append(f"| {m} | {e['correct']} | {e['ex']:.2f}% | {vs} | {pt} | {ct} | {p50s} |")
    (run_dir / "comparison.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote unified summary to {run_dir / 'comparison.md'}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="Path to model JSON config.")
    parser.add_argument("--base-url", help="Override base_url from config (e.g. https://maas.whu.edu.cn/v1).")
    parser.add_argument("--api-key", help="Override api_key from config.")
    parser.add_argument("--model", help="Override model name from config (e.g. deepseek-v4-flash).")
    parser.add_argument("--token-param", choices=("max_tokens", "max_completion_tokens"), help="Override token limit key.")
    parser.add_argument("--temperature", type=float, help="Override sampling temperature.")
    parser.add_argument("--reasoning-effort", help="Optional reasoning_effort (e.g. high) for reasoning models.")
    parser.add_argument("--run-name", help="Subdirectory under benchmark/runs/. Defaults to config name.")
    parser.add_argument("--methods", nargs="+", default=["all"], choices=(*ALL_METHODS, "all"),
                        help="Methods to execute: direct, dail_sql, mac_sql, grainsql, or all.")
    parser.add_argument("--grainsql-arms", nargs="+", default=["ours_full"], choices=tuple(GRAINSQL_ARMS),
                        help="GrainSQL arms to run (default: ours_full; add ours_wo_skill ours_wo_contract for full ablation).")
    parser.add_argument("--no-execution-repair", action="store_true", help="Disable GrainSQL de-anchored execution repair.")
    parser.add_argument("--sample-size", type=int, help="Optional deterministic stratified sample size (e.g. 200 or 500).")
    parser.add_argument("--seed", type=int, default=2024, help="Random seed for --sample-size.")
    parser.add_argument("--db", action="append", help="Optional database filter (repeatable).")
    parser.add_argument("--workers", type=int, default=6, choices=range(1, 33))
    parser.add_argument("--probe", action="store_true", help="Send one minimal test message to verify endpoint & key, then exit.")
    parser.add_argument("--dry-run", action="store_true", help="Validate config, dataset, and local artifacts offline (0 LLM calls).")
    parser.add_argument("--summarize-only", action="store_true", help="Build comparison.md/json from existing checkpoints (0 LLM calls).")
    parser.add_argument("--allow-endpoint-switch", action="store_true",
                        help="Allow resuming an existing SQLite checkpoint after changing base_url/model mirror.")
    args = parser.parse_args()

    config = ModelConfig.from_file(
        args.config if args.config.exists() else None,
        base_url=args.base_url,
        api_key=args.api_key,
        model=args.model,
        token_param=args.token_param,
        temperature=args.temperature,
        reasoning_effort=args.reasoning_effort,
        name=args.run_name,
    )
    client = OpenAICompatClient(config)
    run_dir = DEFAULT_RUNS_DIR / (args.run_name or config.name)

    if args.probe:
        reply = client.probe()
        safe = {k: v for k, v in reply.items() if k != "content"}
        safe["content_preview"] = (reply.get("content") or "")[:80]
        print(json.dumps(safe, ensure_ascii=False, indent=2))
        return 0 if reply.get("status") == "response" else 1

    all_questions = load_questions()
    questions = all_questions
    if args.db:
        unknown = set(args.db) - {q["db_id"] for q in all_questions.values()}
        if unknown:
            parser.error(f"Unknown db_id(s): {sorted(unknown)}")
        questions = {cid: q for cid, q in all_questions.items() if q["db_id"] in set(args.db)}
    if args.sample_size is not None:
        questions = stratified_sample(questions, args.sample_size, args.seed)

    selected_methods = ALL_METHODS if "all" in args.methods else tuple(dict.fromkeys(args.methods))

    if args.dry_run:
        checks = {
            "config_public": config.public_identity(),
            "api_key_present": bool(config.api_key and not config.api_key.startswith("REPLACE_")),
            "run_dir": str(run_dir),
            "selected_questions": len(questions),
            "selected_methods": list(selected_methods),
            "grainsql_arms": list(args.grainsql_arms),
            "execution_repair": not args.no_execution_repair,
            "skill_runtime_exists": DEFAULT_SKILL_RUNTIME.is_file(),
            "idiom_dir_exists": DEFAULT_IDIOM_DIR.is_dir(),
            "dail_caches_ready": bool(list(DAIL_CACHE_DIR.glob("links-*.json")) and list(DAIL_CACHE_DIR.glob("mpnet-*.npy"))),
            "mac_core_exists": (MAC_DIR / "core" / "chat_manager.py").is_file(),
        }
        print(json.dumps(checks, ensure_ascii=False, indent=2))
        return 0

    if args.summarize_only:
        build_comparison(questions, run_dir, config)
        return 0

    run_dir.mkdir(parents=True, exist_ok=True)
    for method in selected_methods:
        if method == "direct":
            run_direct(questions, client, run_dir, args.workers)
        elif method == "dail_sql":
            run_dail_sql(questions, client, run_dir, args.workers)
        elif method == "mac_sql":
            run_mac_sql(questions, client, run_dir, args.workers, allow_identity_switch=args.allow_endpoint_switch)
        elif method == "grainsql":
            run_grainsql(
                questions, client, run_dir, args.workers,
                selected_arms=tuple(args.grainsql_arms),
                execution_repair=not args.no_execution_repair,
                allow_identity_switch=args.allow_endpoint_switch,
            )
    build_comparison(questions, run_dir, config)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
