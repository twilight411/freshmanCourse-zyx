"""Isolated, resumable K=1 runner for Evidence-Formula Compliance Audit.

Reads the current best strict K=1 pipeline (grainsql + pilot_projection_pruning +
pilot_deanchor_unresolved) READ-ONLY, audits ONLY queries where evidence defines
arithmetic formula(s) omitted from the SQL AST, and writes checkpoints to
runs/<run-name>/pilot_evidence_formula/.
"""

import argparse
from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import json
from math import comb
from pathlib import Path
import sqlite3
import sys
from threading import Event
from time import monotonic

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

from llm_provider import ModelConfig, OpenAICompatClient
from bird_dev2024_ceiling import score_question
from bird_dev2024_n1_experiment import DB_ROOT, input_schema, load_questions
from bird_dev2024_stage4_eval import Journal
from n4_evidence_formula_audit import (
    EVIDENCE_FORMULA_PROMPT,
    needs_evidence_formula_audit,
    parse_formula_audit_response,
    verify_formula_rewrite,
)
from n4_projection_pruning import preview_sql_rows

DEFAULT_CONFIG = BENCH_DIR / "model_config.local.json"
DEFAULT_RUNS_DIR = BENCH_DIR / "runs"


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


def _audit_one(cid, q, orig_sql, schema, client: OpenAICompatClient, stop: Event):
    started = monotonic()
    db_path = DB_ROOT / q["db_id"] / f"{q['db_id']}.sqlite"
    st, preview = preview_sql_rows(db_path, orig_sql)
    payload = {
        "question": q["question"],
        "question_evidence": q.get("evidence") or "",
        "schema": schema,
        "current_sql": orig_sql,
        "preview_rows": preview if st == "ok" else [],
    }
    messages = [
        {"role": "system", "content": EVIDENCE_FORMULA_PROMPT},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]
    ans = client.complete_messages(messages, stop=stop)
    elapsed_ms = round((monotonic() - started) * 1000)
    if ans.get("status") != "response" or ans.get("finish_reason") != "stop":
        return {"case_id": cid, "stage": "audit", "retryable": True,
                "error": f"Provider incomplete: {ans.get('status')}/{ans.get('finish_reason')}"}

    usage = ans.get("usage") or {}
    want_mod, cand_sql = parse_formula_audit_response(ans.get("content") or "")
    final_sql = orig_sql
    modified = False
    guard_rejected = False
    if want_mod and cand_sql:
        if verify_formula_rewrite(db_path, orig_sql, cand_sql):
            final_sql = cand_sql
            modified = True
        else:
            guard_rejected = True

    return {
        "case_id": cid,
        "stage": "audit",
        "original_sql": orig_sql,
        "audited_sql": final_sql,
        "modified": modified,
        "guard_rejected": guard_rejected,
        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
        "completion_tokens": int(usage.get("completion_tokens") or 0),
        "elapsed_ms": elapsed_ms,
    }


def load_current_k1_state(run_dir: Path):
    base_arms = _load_latest_jsonl(run_dir / "grainsql" / "arms.jsonl", arm_filter="ours_full")
    base_scores = _load_latest_jsonl(run_dir / "grainsql" / "scores.jsonl")
    prune_rows = _load_latest_jsonl(run_dir / "pilot_projection_pruning" / "pruned.jsonl")
    prune_scores = _load_latest_jsonl(run_dir / "pilot_projection_pruning" / "scores.jsonl")
    deanchor_arms = _load_latest_jsonl(run_dir / "pilot_deanchor_unresolved" / "arms.jsonl", arm_filter="ours_full")
    deanchor_scores = _load_latest_jsonl(run_dir / "pilot_deanchor_unresolved" / "scores.jsonl")

    cur_sql, cur_ex = {}, {}
    scorable = sorted([c for c, r in base_scores.items() if not r.get("gold_error")])
    for c in scorable:
        if c in deanchor_scores and c in deanchor_arms:
            cur_sql[c] = deanchor_arms[c].get("sql")
            cur_ex[c] = _arm_ex(deanchor_scores[c])
        elif c in prune_scores and c in prune_rows:
            cur_sql[c] = prune_rows[c].get("pruned_sql")
            cur_ex[c] = _arm_ex(prune_scores[c])
        else:
            cur_sql[c] = (base_arms.get(c) or {}).get("sql")
            cur_ex[c] = _arm_ex(base_scores[c])
    return scorable, cur_sql, cur_ex


def summarize(selected, scorable, cur_ex, audit_rows, audit_scores, questions, run_dir: Path):
    done_sel = [c for c in selected if c in audit_scores and not audit_scores[c].get("gold_error")]
    if not done_sel:
        print("[formula] No scored cases yet.")
        return

    def new_ex(cid):
        return _arm_ex(audit_scores[cid]) if cid in audit_scores else cur_ex[cid]

    gained, lost = [], []
    mod_cnt = guard_rej = pt = ct = 0
    by_db = defaultdict(lambda: [0, 0, 0])
    for cid in done_sel:
        oex = cur_ex[cid]
        nex = _arm_ex(audit_scores[cid])
        ar = audit_rows.get(cid, {})
        if ar.get("modified"):
            mod_cnt += 1
        if ar.get("guard_rejected"):
            guard_rej += 1
        pt += int(ar.get("prompt_tokens") or 0)
        ct += int(ar.get("completion_tokens") or 0)
        db = questions[cid]["db_id"]
        by_db[db][0] += 1
        if oex == 0 and nex == 1:
            gained.append((cid, db, questions[cid]["difficulty"]))
            by_db[db][1] += 1
        elif oex == 1 and nex == 0:
            lost.append((cid, db, questions[cid]["difficulty"]))
            by_db[db][2] += 1

    old_full = sum(cur_ex[c] for c in scorable)
    new_full = sum(new_ex(c) for c in scorable)
    net = len(gained) - len(lost)
    p_val = _mcnemar_exact(len(gained), len(lost))

    print(f"\n================ Evidence-Formula Compliance Audit Summary (N={len(done_sel)}/{len(selected)}) ================")
    print(f"Modified SQLs     : {mod_cnt}/{len(done_sel)} (guard_rejected={guard_rej})")
    print(f"Paired transitions: 0->1 = {len(gained)}, 1->0 = {len(lost)} | Net = {net:+d} (exact McNemar p={p_val:.4g})")
    print(f"Full-{len(scorable)} EX     : {old_full}/{len(scorable)} ({old_full/len(scorable)*100:.2f}%) "
          f"-> {new_full}/{len(scorable)} ({new_full/len(scorable)*100:.2f}%) [{net:+d} cases]")
    print(f"Avg Audit Cost    : prompt={pt/len(done_sel):.0f}, comp={ct/len(done_sel):.0f} "
          f"({pt/len(scorable):.0f} prompt / {ct/len(scorable):.0f} comp amortized over {len(scorable)})")

    mac_db = run_dir / "mac_sql" / "checkpoint.sqlite"
    if mac_db.exists():
        conn = sqlite3.connect(str(mac_db))
        mac = {cid: json.loads(pl) for cid, pl in conn.execute("SELECT case_id, payload FROM records").fetchall() if "ex" in json.loads(pl)}
        conn.close()
        ov = [c for c in scorable if c in mac]
        if ov:
            g_old = sum(cur_ex[c] for c in ov)
            g_new = sum(new_ex(c) for c in ov)
            m_ok = sum(int(mac[c].get("ex") or 0) for c in ov)
            b = sum(1 for c in ov if new_ex(c) == 1 and int(mac[c].get("ex") or 0) == 0)
            l = sum(1 for c in ov if new_ex(c) == 0 and int(mac[c].get("ex") or 0) == 1)
            print(f"\nAligned vs MAC-SQL (N={len(ov)}):")
            print(f"  GrainSQL Before : {g_old}/{len(ov)} = {g_old/len(ov)*100:.2f}%")
            print(f"  GrainSQL +Audit : {g_new}/{len(ov)} = {g_new/len(ov)*100:.2f}%  (vs MAC: {b}->{l}, net {b-l:+d}, p={_mcnemar_exact(b, l):.4g})")
            print(f"  MAC-SQL         : {m_ok}/{len(ov)} = {m_ok/len(ov)*100:.2f}%")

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
    parser.add_argument("--out-name", default="pilot_evidence_formula")
    parser.add_argument("--workers", type=int, default=10, choices=range(1, 33))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--summarize-only", action="store_true")
    args = parser.parse_args()

    run_dir = DEFAULT_RUNS_DIR / args.run_name
    out_dir = run_dir / args.out_name
    questions = load_questions()
    scorable, cur_sql, cur_ex = load_current_k1_state(run_dir)

    selected = [c for c in scorable if needs_evidence_formula_audit(questions[c], cur_sql[c])]
    if args.dry_run:
        by_db = defaultdict(int)
        for c in selected:
            by_db[questions[c]["db_id"]] += 1
        ok_now = sum(cur_ex[c] for c in selected)
        print(json.dumps({
            "run_dir": str(run_dir),
            "out_dir": str(out_dir),
            "selected_formula_audit_cases": len(selected),
            "current_ex_on_selected": f"{ok_now}/{len(selected)} ({ok_now/max(1,len(selected))*100:.2f}%)",
            "by_db": dict(sorted(by_db.items())),
        }, ensure_ascii=False, indent=2))
        return 0

    base_id = {"method": "grainsql_evidence_formula_audit", "source_run": args.run_name, "count": len(selected)}
    audit_journal = Journal(out_dir / "audited.jsonl", {**base_id, "stage": "audit"}, allow_identity_switch=True)
    score_journal = Journal(out_dir / "scores.jsonl", {**base_id, "stage": "score"}, allow_identity_switch=True)

    if args.summarize_only:
        audit_rows = {cid: row for (cid, _), row in audit_journal.rows.items()}
        audit_scores = {cid: row for (cid, _), row in score_journal.rows.items()}
        summarize(selected, scorable, cur_ex, audit_rows, audit_scores, questions, run_dir)
        return 0

    config = ModelConfig.from_file(args.config)
    client = OpenAICompatClient(config)
    stop = Event()
    schemas = {db_id: input_schema(db_id) for db_id in sorted({questions[c]["db_id"] for c in selected})}

    pending = [cid for cid in selected if (cid, "audit") not in audit_journal.rows]
    print(f"[formula] total={len(selected)} done={len(selected) - len(pending)} pending={len(pending)} model={config.model}", flush=True)
    if pending:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            def _on_done(_cid, fut):
                row = fut.result()
                audit_journal.add(row)
                if row.get("retryable"):
                    print(f"[formula] {row['case_id']} retryable: {row.get('error')}", flush=True)
                else:
                    done_cnt = sum(1 for c in selected if (c, "audit") in audit_journal.rows)
                    if done_cnt % 10 == 0 or done_cnt == len(selected):
                        print(f"[formula] {done_cnt}/{len(selected)} ({row['case_id']} mod={row['modified']})", flush=True)

            _run_sliding_pool(
                pool, pending,
                lambda p, c: p.submit(_audit_one, c, questions[c], cur_sql[c], schemas[questions[c]["db_id"]], client, stop),
                stop, args.workers, _on_done,
            )
        if stop.is_set():
            raise RuntimeError("[formula] paused due to provider error; re-run the same command to resume.")

    to_score = []
    for cid in selected:
        if (cid, "score") in score_journal.rows:
            continue
        if (cid, "audit") in audit_journal.rows:
            sql = audit_journal.rows[(cid, "audit")]["audited_sql"]
            q = questions[cid]
            to_score.append((cid, q["db_id"], q["difficulty"], q["SQL"], {"ours_full": sql} if sql else {}, {}, False))

    print(f"[formula] scoring pending={len(to_score)}", flush=True)
    if to_score:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            for idx, (cid, res) in enumerate(pool.map(score_question, to_score), 1):
                score_journal.add({"case_id": cid, "stage": "score", **res})
                if idx % 20 == 0 or idx == len(to_score):
                    print(f"[formula] scored {idx}/{len(to_score)}", flush=True)

    audit_rows = {cid: row for (cid, _), row in audit_journal.rows.items()}
    audit_scores = {cid: row for (cid, _), row in score_journal.rows.items()}
    summarize(selected, scorable, cur_ex, audit_rows, audit_scores, questions, run_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
