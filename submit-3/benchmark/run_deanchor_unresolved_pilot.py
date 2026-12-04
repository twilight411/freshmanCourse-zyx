"""Isolated, resumable K=1 pilot for Unresolved-Binding N1 De-Anchoring (+ Projection Pruning).

Reuses frozen upstream.jsonl (0 upstream calls) and NEVER modifies existing grainsql/ or
pilot_projection_pruning/ directories. Runs ONLY on scorable cases whose original fallback
reason was 'N1 has unresolved bindings' (219 cases on deepseek-flash).
"""

import argparse
from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from functools import partial
import json
from math import comb
import os
from pathlib import Path
import sqlite3
import sys
from threading import Event

BENCH_DIR = Path(__file__).resolve().parent
WORKSPACE = BENCH_DIR.parent
RSI_DIR = WORKSPACE / "RSI" / "services" / "rsi-memory-agent"
DAIL_DIR = WORKSPACE / "DAIL-SQL"

for extra_path in (
    WORKSPACE / "RSI" / ".runtime" / "rsi-memory-python",
    DAIL_DIR / ".runtime" / "python",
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
from bird_dev2024_luna_n4_workflows import Pilot
from bird_dev2024_n1_experiment import DB_ROOT, load_questions
from bird_dev2024_stage4_eval import (
    DEFAULT_IDIOM_DIR,
    OURS as GRAINSQL_ARMS,
    Journal,
    arm_row,
)
from n3_idiom_retrieval import IdiomIndex
from n4_projection_pruning import (
    PROJECTION_PRUNING_PROMPT,
    build_pruning_user_payload,
    extract_top_selects,
    parse_keep_indices,
    preview_sql_rows,
    prune_select_columns,
    verify_pruned_sql,
)

DEFAULT_CONFIG = BENCH_DIR / "model_config.local.json"
DEFAULT_RUNS_DIR = BENCH_DIR / "runs"
DEFAULT_SKILL_RUNTIME = RSI_DIR / "generated" / "stage4" / "train" / "skills.sqlite"
DEFAULT_SKILL_RELEASE = "typed-skills-5051bb3ca4587d98152375f9"


def _load_latest_jsonl(path: Path, *, arm_filter=None):
    out = {}
    if not path.exists():
        return out
    with path.open(encoding="utf-8") as stream:
        next(stream, None)
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("retryable"):
                continue
            if arm_filter and row.get("stage") != arm_filter and row.get("arm") != arm_filter:
                continue
            cid = row.get("case_id")
            if cid:
                out[cid] = row
    return out


def _arm_ex(score_row, arm="ours_full"):
    cands = score_row.get("candidates") or {}
    if isinstance(cands, str):
        cands = json.loads(cands)
    return int((cands.get(arm) or {}).get("ex") or 0)


def _mcnemar_exact(gains: int, losses: int) -> float:
    n = gains + losses
    if n == 0:
        return 1.0
    k = min(gains, losses)
    return min(1.0, 2.0 * sum(comb(n, i) for i in range(k + 1)) / (2 ** n))


def _run_sliding_pool(pool, items, submit_fn, stop_event, workers, on_done):
    it = iter(items)
    in_flight = {}
    max_in_flight = max(workers, workers * 2)

    def _fill():
        while not stop_event.is_set() and len(in_flight) < max_in_flight:
            try:
                item = next(it)
            except StopIteration:
                break
            in_flight[submit_fn(pool, item)] = item

    _fill()
    while in_flight:
        done_futs, _ = wait(list(in_flight), return_when=FIRST_COMPLETED)
        for fut in done_futs:
            item = in_flight.pop(fut)
            on_done(item, fut)
        _fill()


def _run_one_case(cid, q, pilot, up_row, crn_cache, client: OpenAICompatClient, stop: Event, apply_prune: bool):
    row = arm_row(cid, q, "ours_full", pilot, up_row, crn_cache)
    if row.get("retryable"):
        return row
    sql = row.get("sql")
    row["pruned_modified"] = False
    row["prune_prompt_tokens"] = 0
    row["prune_completion_tokens"] = 0
    if apply_prune and sql:
        sels = extract_top_selects(sql)
        if sels is not None:
            db_path = DB_ROOT / q["db_id"] / f"{q['db_id']}.sqlite"
            st, preview = preview_sql_rows(db_path, sql)
            payload = build_pruning_user_payload(q, sql, sels, preview if st == "ok" else [])
            messages = [
                {"role": "system", "content": PROJECTION_PRUNING_PROMPT},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ]
            ans = client.complete_messages(messages, stop=stop)
            if ans.get("status") != "response" or ans.get("finish_reason") != "stop":
                return {"case_id": cid, "stage": "ours_full", "retryable": True,
                        "error": f"Prune provider incomplete: {ans.get('status')}/{ans.get('finish_reason')}"}
            usage = ans.get("usage") or {}
            row["prune_prompt_tokens"] = int(usage.get("prompt_tokens") or 0)
            row["prune_completion_tokens"] = int(usage.get("completion_tokens") or 0)
            keep = parse_keep_indices(ans.get("content") or "", len(sels))
            if keep is not None and keep != list(range(len(sels))):
                try:
                    cand = prune_select_columns(sql, keep)
                    if verify_pruned_sql(db_path, sql, cand):
                        row["sql_before_prune"] = sql
                        row["sql"] = cand
                        row["pruned_modified"] = True
                except Exception:
                    pass
    return row


def summarize(selected, base_scores, prune_scores, pilot_arms, pilot_scores, questions, run_dir: Path):
    scorable_all = sorted([c for c, r in base_scores.items() if not r.get("gold_error")])
    done_sel = [c for c in selected if c in pilot_scores and not pilot_scores[c].get("gold_error")]
    if not done_sel:
        print("[deanchor] No scored cases yet.")
        return

    def ref_ex(cid):
        return _arm_ex(prune_scores[cid]) if cid in prune_scores else _arm_ex(base_scores[cid])

    def new_ex(cid):
        return _arm_ex(pilot_scores[cid]) if cid in pilot_scores else ref_ex(cid)

    gained, lost = [], []
    by_db = defaultdict(lambda: [0, 0, 0])
    for cid in done_sel:
        oex = ref_ex(cid)
        nex = _arm_ex(pilot_scores[cid])
        db = questions[cid]["db_id"]
        by_db[db][0] += 1
        if oex == 0 and nex == 1:
            gained.append((cid, db, questions[cid]["difficulty"]))
            by_db[db][1] += 1
        elif oex == 1 and nex == 0:
            lost.append((cid, db, questions[cid]["difficulty"]))
            by_db[db][2] += 1

    ref_sub_ok = sum(ref_ex(c) for c in done_sel)
    new_sub_ok = sum(_arm_ex(pilot_scores[c]) for c in done_sel)
    ref_full_ok = sum(ref_ex(c) for c in scorable_all)
    new_full_ok = sum(new_ex(c) for c in scorable_all)
    net = len(gained) - len(lost)
    p_val = _mcnemar_exact(len(gained), len(lost))

    print(f"\n================ Unresolved-Binding N1 De-Anchoring Summary (N={len(done_sel)}/{len(selected)}) ================")
    print(f"On 219-case subset : Before={ref_sub_ok}/{len(done_sel)} ({ref_sub_ok/len(done_sel)*100:.2f}%) "
          f"-> After={new_sub_ok}/{len(done_sel)} ({new_sub_ok/len(done_sel)*100:.2f}%)")
    print(f"Paired transitions : 0->1 = {len(gained)}, 1->0 = {len(lost)} | Net = {net:+d} (exact McNemar p={p_val:.4g})")
    print(f"Full-{len(scorable_all)} EX      : {ref_full_ok}/{len(scorable_all)} ({ref_full_ok/len(scorable_all)*100:.2f}%) "
          f"-> {new_full_ok}/{len(scorable_all)} ({new_full_ok/len(scorable_all)*100:.2f}%) [{net:+d} cases]")

    mac_db = run_dir / "mac_sql" / "checkpoint.sqlite"
    if mac_db.exists():
        conn = sqlite3.connect(str(mac_db))
        mac = {cid: json.loads(pl) for cid, pl in conn.execute("SELECT case_id, payload FROM records").fetchall() if "ex" in json.loads(pl)}
        conn.close()
        ov = [c for c in scorable_all if c in mac]
        if ov:
            g_old = sum(ref_ex(c) for c in ov)
            g_new = sum(new_ex(c) for c in ov)
            m_ok = sum(int(mac[c].get("ex") or 0) for c in ov)
            b = sum(1 for c in ov if new_ex(c) == 1 and int(mac[c].get("ex") or 0) == 0)
            l = sum(1 for c in ov if new_ex(c) == 0 and int(mac[c].get("ex") or 0) == 1)
            print(f"\nAligned vs MAC-SQL (N={len(ov)}):")
            print(f"  GrainSQL+Prune (Before): {g_old}/{len(ov)} = {g_old/len(ov)*100:.2f}%")
            print(f"  GrainSQL +3pt-DeAnchor : {g_new}/{len(ov)} = {g_new/len(ov)*100:.2f}%  (vs MAC: {b}->{l}, net {b-l:+d}, p={_mcnemar_exact(b, l):.4g})")
            print(f"  MAC-SQL                : {m_ok}/{len(ov)} = {m_ok/len(ov)*100:.2f}%")

    print("\nBy Database:")
    print(f"  {'db_id':<26} {'N':>4} {'0->1':>5} {'1->0':>5} {'Net':>5}")
    for db, (cnt, g, l) in sorted(by_db.items()):
        print(f"  {db:<26} {cnt:>4} {g:>5} {l:>5} {g - l:>+5}")

    if gained:
        print(f"\nFixed (0->1, {len(gained)}): " + ", ".join(f"{c}({db})" for c, db, _ in gained[:25]))
    if lost:
        print(f"Regressed (1->0, {len(lost)}): " + ", ".join(f"{c}({db})" for c, db, _ in lost[:25]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--run-name", default="whu-deepseek-v4-flash-dev500")
    parser.add_argument("--out-name", default="pilot_deanchor_unresolved")
    parser.add_argument("--no-prune", action="store_true", help="Skip projection pruning on the regenerated SQL.")
    parser.add_argument("--workers", type=int, default=10, choices=range(1, 33))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--summarize-only", action="store_true")
    args = parser.parse_args()

    run_dir = DEFAULT_RUNS_DIR / args.run_name
    base_gs_dir = run_dir / "grainsql"
    prune_dir = run_dir / "pilot_projection_pruning"
    out_dir = run_dir / args.out_name

    questions = load_questions()
    base_up = _load_latest_jsonl(base_gs_dir / "upstream.jsonl")
    base_arms = _load_latest_jsonl(base_gs_dir / "arms.jsonl", arm_filter="ours_full")
    base_scores = _load_latest_jsonl(base_gs_dir / "scores.jsonl")
    prune_scores = _load_latest_jsonl(prune_dir / "scores.jsonl")

    selected = sorted([
        cid for cid, sc in base_scores.items()
        if not sc.get("gold_error")
        and str((base_arms.get(cid) or {}).get("fallback") or "") == "N1 has unresolved bindings"
    ])

    if args.dry_run:
        by_db = defaultdict(int)
        for c in selected:
            by_db[questions[c]["db_id"]] += 1
        ref_ok = sum(_arm_ex(prune_scores[c]) if c in prune_scores else _arm_ex(base_scores[c]) for c in selected)
        print(json.dumps({
            "run_dir": str(run_dir),
            "out_dir": str(out_dir),
            "selected_unresolved_n1_cases": len(selected),
            "current_ex_on_selected": f"{ref_ok}/{len(selected)} ({ref_ok/max(1,len(selected))*100:.2f}%)",
            "by_db": dict(sorted(by_db.items())),
        }, ensure_ascii=False, indent=2))
        return 0

    base_id = {"method": "grainsql_deanchor_unresolved", "source_run": args.run_name, "count": len(selected)}
    arms_journal = Journal(out_dir / "arms.jsonl", {**base_id, "stage": "arms"}, allow_identity_switch=True)
    scores_journal = Journal(out_dir / "scores.jsonl", {**base_id, "stage": "scores"}, allow_identity_switch=True)

    if args.summarize_only:
        pilot_arms = {cid: row for (cid, _), row in arms_journal.rows.items()}
        pilot_scores = {cid: row for (cid, _), row in scores_journal.rows.items()}
        summarize(selected, base_scores, prune_scores, pilot_arms, pilot_scores, questions, run_dir)
        return 0

    config = ModelConfig.from_file(args.config)
    client = OpenAICompatClient(config)
    crn_cache = ModelRequestCache(out_dir / "n4_crn_cache.jsonl", config)
    stop = Event()
    gen_fn = partial(client.generate_rsi, stop=stop)

    dev_databases = {q["db_id"] for q in questions.values()}
    idiom_index = IdiomIndex(DEFAULT_IDIOM_DIR, dev_databases=dev_databases)
    spec = GRAINSQL_ARMS["ours_full"]
    pilot = Pilot(
        config.api_key,
        skill_runtime=DEFAULT_SKILL_RUNTIME,
        skill_release=DEFAULT_SKILL_RELEASE,
        use_skills=spec.use_skills,
        verify_contract=spec.verify_contract,
        contract_policy="retry_then_deliver",
        idiom_index=idiom_index,
        execution_repair=True,
        completeness_gate=True,
        n1_invalid_fallback=True,
        deanchor_unresolved_n1=True,
    )
    for db_id in sorted({questions[c]["db_id"] for c in selected}):
        pilot.ensure_database(db_id)
    pilot.generate = crn_cache.wrap(gen_fn)

    pending = [cid for cid in selected if (cid, "ours_full") not in arms_journal.rows]
    print(f"[deanchor] total={len(selected)} done={len(selected) - len(pending)} pending={len(pending)} model={config.model}", flush=True)
    if pending:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            def _on_done(_cid, fut):
                row = fut.result()
                arms_journal.add(row)
                if row.get("retryable"):
                    print(f"[deanchor] {row['case_id']} retryable: {row.get('error')}", flush=True)
                else:
                    done_cnt = sum(1 for c in selected if (c, "ours_full") in arms_journal.rows)
                    if done_cnt % 10 == 0 or done_cnt == len(selected):
                        print(f"[deanchor] arms {done_cnt}/{len(selected)} ({row['case_id']})", flush=True)

            _run_sliding_pool(
                pool, pending,
                lambda p, c: p.submit(_run_one_case, c, questions[c], pilot, base_up[c], crn_cache, client, stop, not args.no_prune),
                stop, args.workers, _on_done,
            )
        if stop.is_set():
            raise RuntimeError("[deanchor] paused due to provider error; re-run the same command to resume.")

    to_score = []
    for cid in selected:
        if (cid, "score") in scores_journal.rows:
            continue
        if (cid, "ours_full") in arms_journal.rows:
            sql = arms_journal.rows[(cid, "ours_full")].get("sql")
            q = questions[cid]
            to_score.append((cid, q["db_id"], q["difficulty"], q["SQL"], {"ours_full": sql} if sql else {}, {}, False))

    print(f"[deanchor] scoring pending={len(to_score)}", flush=True)
    if to_score:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            for idx, (cid, res) in enumerate(pool.map(score_question, to_score), 1):
                scores_journal.add({"case_id": cid, "stage": "score", **res})
                if idx % 25 == 0 or idx == len(to_score):
                    print(f"[deanchor] scored {idx}/{len(to_score)}", flush=True)

    pilot_arms = {cid: row for (cid, _), row in arms_journal.rows.items()}
    pilot_scores = {cid: row for (cid, _), row in scores_journal.rows.items()}
    summarize(selected, base_scores, prune_scores, pilot_arms, pilot_scores, questions, run_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
