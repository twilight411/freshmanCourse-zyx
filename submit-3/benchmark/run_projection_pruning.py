"""Isolated, resumable runner for De-Anchored Output-Projection Pruning.

Reads an existing GrainSQL run READ-ONLY, applies lightweight AST-guarded output-column
pruning ONLY to queries with >= 2 top-level SELECT expressions, saves checkpoints to
runs/<run-name>/pilot_projection_pruning/, and reports exact paired deltas and aligned
baselines (Direct, DAIL-SQL, MAC-SQL).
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
from bird_dev2024_n1_experiment import DB_ROOT, load_questions
from bird_dev2024_stage4_eval import Journal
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


def _load_latest_jsonl(path: Path, *, arm_filter=None):
    out = {}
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


def _prune_one(cid, q, orig_sql, top_selects, client: OpenAICompatClient, stop: Event):
    started = monotonic()
    db_path = DB_ROOT / q["db_id"] / f"{q['db_id']}.sqlite"
    st, preview = preview_sql_rows(db_path, orig_sql)
    preview_rows = preview if st == "ok" else []
    payload = build_pruning_user_payload(q, orig_sql, top_selects, preview_rows)
    messages = [
        {"role": "system", "content": PROJECTION_PRUNING_PROMPT},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]
    ans = client.complete_messages(messages, stop=stop)
    elapsed_ms = round((monotonic() - started) * 1000)
    if ans.get("status") != "response" or ans.get("finish_reason") != "stop":
        return {"case_id": cid, "stage": "prune", "retryable": True,
                "error": f"Provider incomplete: {ans.get('status')}/{ans.get('finish_reason')}"}

    usage = ans.get("usage") or {}
    keep = parse_keep_indices(ans.get("content") or "", len(top_selects))
    pruned_sql = orig_sql
    modified = False
    guard_rejected = False

    if keep is not None and keep != list(range(len(top_selects))):
        try:
            candidate_sql = prune_select_columns(orig_sql, keep)
            if verify_pruned_sql(db_path, orig_sql, candidate_sql):
                pruned_sql = candidate_sql
                modified = True
            else:
                guard_rejected = True
        except Exception:
            guard_rejected = True

    return {
        "case_id": cid,
        "stage": "prune",
        "original_sql": orig_sql,
        "pruned_sql": pruned_sql,
        "num_orig_cols": len(top_selects),
        "keep_indices": keep,
        "modified": modified,
        "guard_rejected": guard_rejected,
        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
        "completion_tokens": int(usage.get("completion_tokens") or 0),
        "elapsed_ms": elapsed_ms,
    }


def summarize(selected, base_scores, pruned_rows, pruned_scores, questions, run_dir: Path):
    scorable_all = sorted([c for c, r in base_scores.items() if not r.get("gold_error")])
    done_sel = [c for c in selected if c in pruned_scores and not pruned_scores[c].get("gold_error")]
    if not done_sel:
        print("[prune] No scored cases yet.")
        return

    gained, lost = [], []
    mod_cnt = guard_rej_cnt = 0
    pt = ct = 0
    by_db = defaultdict(lambda: [0, 0, 0])  # N, 0->1, 1->0

    for cid in done_sel:
        oex = _arm_ex(base_scores[cid])
        nex = _arm_ex(pruned_scores[cid])
        pr = pruned_rows.get(cid, {})
        if pr.get("modified"):
            mod_cnt += 1
        if pr.get("guard_rejected"):
            guard_rej_cnt += 1
        pt += int(pr.get("prompt_tokens") or 0)
        ct += int(pr.get("completion_tokens") or 0)
        db = questions[cid]["db_id"]
        by_db[db][0] += 1
        if oex == 0 and nex == 1:
            gained.append((cid, db, questions[cid]["difficulty"]))
            by_db[db][1] += 1
        elif oex == 1 and nex == 0:
            lost.append((cid, db, questions[cid]["difficulty"]))
            by_db[db][2] += 1

    base_full_ok = sum(_arm_ex(base_scores[c]) for c in scorable_all)
    new_full_ok = sum(
        _arm_ex(pruned_scores[c]) if c in pruned_scores else _arm_ex(base_scores[c])
        for c in scorable_all
    )
    net = len(gained) - len(lost)
    p_val = _mcnemar_exact(len(gained), len(lost))

    print(f"\n================ De-Anchored Projection Pruning Summary (N={len(done_sel)}/{len(selected)}) ================")
    print(f"Modified SQLs     : {mod_cnt}/{len(done_sel)} (guard_rejected={guard_rej_cnt})")
    print(f"Paired transitions: 0->1 = {len(gained)}, 1->0 = {len(lost)} | Net = {net:+d} (exact McNemar p={p_val:.4g})")
    print(f"Full-{len(scorable_all)} EX     : {base_full_ok}/{len(scorable_all)} ({base_full_ok/len(scorable_all)*100:.2f}%) "
          f"-> {new_full_ok}/{len(scorable_all)} ({new_full_ok/len(scorable_all)*100:.2f}%) [{net:+d} cases]")
    print(f"Avg Pruning Cost  : prompt={pt/len(done_sel):.0f}, comp={ct/len(done_sel):.0f} tokens across pruned subset "
          f"({pt/len(scorable_all):.0f} prompt / {ct/len(scorable_all):.0f} comp amortized over {len(scorable_all)})")

    # Compare against baselines in run_dir if present
    def _new_ex(cid):
        return _arm_ex(pruned_scores[cid]) if cid in pruned_scores else _arm_ex(base_scores[cid])

    mac_db = run_dir / "mac_sql" / "checkpoint.sqlite"
    if mac_db.exists():
        conn = sqlite3.connect(str(mac_db))
        mac = {cid: json.loads(pl) for cid, pl in conn.execute("SELECT case_id, payload FROM records").fetchall() if "ex" in json.loads(pl)}
        conn.close()
        ov = [c for c in scorable_all if c in mac]
        if ov:
            g_old = sum(_arm_ex(base_scores[c]) for c in ov)
            g_new = sum(_new_ex(c) for c in ov)
            m_ok = sum(int(mac[c].get("ex") or 0) for c in ov)
            b = sum(1 for c in ov if _new_ex(c) == 1 and int(mac[c].get("ex") or 0) == 0)
            l = sum(1 for c in ov if _new_ex(c) == 0 and int(mac[c].get("ex") or 0) == 1)
            print(f"\nAligned vs MAC-SQL (N={len(ov)}):")
            print(f"  GrainSQL Before : {g_old}/{len(ov)} = {g_old/len(ov)*100:.2f}%")
            print(f"  GrainSQL +Prune : {g_new}/{len(ov)} = {g_new/len(ov)*100:.2f}%  (vs MAC: {b}->{l}, net {b-l:+d}, p={_mcnemar_exact(b, l):.4g})")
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
    parser.add_argument("--source-dir", type=Path,
                        help="Optional direct path to a grainsql directory (e.g. dev1534_exec_repair_v2).")
    parser.add_argument("--out-name", default="pilot_projection_pruning")
    parser.add_argument("--workers", type=int, default=10, choices=range(1, 33))
    parser.add_argument("--rerun-unmodified-cte", action="store_true",
                        help="Re-run only previously unmodified CTE queries using the upgraded CTE column lineage resolver.")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--summarize-only", action="store_true")
    args = parser.parse_args()

    run_dir = DEFAULT_RUNS_DIR / args.run_name
    base_gs_dir = args.source_dir if args.source_dir else (run_dir / "grainsql")
    out_dir = run_dir / args.out_name

    questions = load_questions()
    base_arms = _load_latest_jsonl(base_gs_dir / "arms.jsonl", arm_filter="ours_full")
    base_scores = _load_latest_jsonl(base_gs_dir / "scores.jsonl")

    targets = {}
    for cid in sorted(base_scores):
        if base_scores[cid].get("gold_error"):
            continue
        sql = (base_arms.get(cid) or {}).get("sql")
        sels = extract_top_selects(sql)
        if sels is not None:
            targets[cid] = (sql, sels)

    selected = sorted(targets)
    if args.dry_run:
        by_db = defaultdict(int)
        for c in selected:
            by_db[questions[c]["db_id"]] += 1
        print(json.dumps({
            "source_dir": str(base_gs_dir),
            "out_dir": str(out_dir),
            "total_multi_col_targets": len(selected),
            "current_ex_on_targets": sum(_arm_ex(base_scores[c]) for c in selected),
            "by_db": dict(sorted(by_db.items())),
        }, ensure_ascii=False, indent=2))
        return 0

    base_id = {"method": "grainsql_projection_pruning", "source": str(base_gs_dir), "count": len(selected)}
    if args.rerun_unmodified_cte and (out_dir / "pruned.jsonl").exists():
        import shutil
        bak_dir = out_dir / "backup_pre_lineage"
        bak_dir.mkdir(parents=True, exist_ok=True)
        for fn in ("pruned.jsonl", "scores.jsonl"):
            src = out_dir / fn
            if src.exists() and not (bak_dir / fn).exists():
                shutil.copy2(src, bak_dir / fn)
        prev = _load_latest_jsonl(out_dir / "pruned.jsonl")
        rerun_ids = {
            cid for cid, row in prev.items()
            if not row.get("modified") and "WITH " in (row.get("original_sql") or "").upper()
        }
        print(f"[prune] --rerun-unmodified-cte: resetting {len(rerun_ids)} unmodified CTE cases (backup in {bak_dir})", flush=True)
        for fn in ("pruned.jsonl", "scores.jsonl"):
            p = out_dir / fn
            if not p.exists():
                continue
            lines = p.read_text(encoding="utf-8").splitlines()
            kept = [lines[0]] + [l for l in lines[1:] if l.strip() and json.loads(l).get("case_id") not in rerun_ids]
            p.write_text("\n".join(kept) + "\n", encoding="utf-8")

    prune_journal = Journal(out_dir / "pruned.jsonl", {**base_id, "stage": "prune"}, allow_identity_switch=True)
    score_journal = Journal(out_dir / "scores.jsonl", {**base_id, "stage": "score"}, allow_identity_switch=True)

    if args.summarize_only:
        pruned_rows = {cid: row for (cid, _), row in prune_journal.rows.items()}
        pruned_scores = {cid: row for (cid, _), row in score_journal.rows.items()}
        summarize(selected, base_scores, pruned_rows, pruned_scores, questions, run_dir)
        return 0

    config = ModelConfig.from_file(args.config)
    client = OpenAICompatClient(config)
    stop = Event()

    pending = [cid for cid in selected if (cid, "prune") not in prune_journal.rows]
    print(f"[prune] total={len(selected)} done={len(selected) - len(pending)} pending={len(pending)} model={config.model}", flush=True)
    if pending:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            def _on_done(_cid, fut):
                row = fut.result()
                prune_journal.add(row)
                if row.get("retryable"):
                    print(f"[prune] {row['case_id']} retryable: {row.get('error')}", flush=True)
                else:
                    done_cnt = sum(1 for c in selected if (c, "prune") in prune_journal.rows)
                    if done_cnt % 10 == 0 or done_cnt == len(selected):
                        print(f"[prune] {done_cnt}/{len(selected)} ({row['case_id']} mod={row['modified']})", flush=True)

            _run_sliding_pool(
                pool, pending,
                lambda p, c: p.submit(_prune_one, c, questions[c], targets[c][0], targets[c][1], client, stop),
                stop, args.workers, _on_done,
            )
        if stop.is_set():
            raise RuntimeError("[prune] paused due to provider error; re-run the same command to resume.")

    to_score = []
    for cid in selected:
        if (cid, "score") in score_journal.rows:
            continue
        if (cid, "prune") in prune_journal.rows:
            sql = prune_journal.rows[(cid, "prune")]["pruned_sql"]
            q = questions[cid]
            to_score.append((cid, q["db_id"], q["difficulty"], q["SQL"], {"ours_full": sql}, {}, False))

    print(f"[prune] scoring pending={len(to_score)}", flush=True)
    if to_score:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            for idx, (cid, res) in enumerate(pool.map(score_question, to_score), 1):
                score_journal.add({"case_id": cid, "stage": "score", **res})
                if idx % 25 == 0 or idx == len(to_score):
                    print(f"[prune] scored {idx}/{len(to_score)}", flush=True)

    pruned_rows = {cid: row for (cid, _), row in prune_journal.rows.items()}
    pruned_scores = {cid: row for (cid, _), row in score_journal.rows.items()}
    summarize(selected, base_scores, pruned_rows, pruned_scores, questions, run_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
