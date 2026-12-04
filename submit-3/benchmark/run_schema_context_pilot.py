"""Isolated, resumable paired pilot testing Schema-Value Grounding on GrainSQL Stage-2 fallback.

Reuses existing upstream.jsonl (0 upstream LLM calls) and NEVER modifies the baseline
grainsql/ directory. Writes all pilot outputs under runs/<run-name>/pilot_schema_context/.
"""

import argparse
from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from functools import partial
import json
from math import comb
import os
from pathlib import Path
import random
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
from bird_dev2024_n1_experiment import load_questions
from bird_dev2024_stage4_eval import (
    DEFAULT_IDIOM_DIR,
    OURS as GRAINSQL_ARMS,
    Journal,
    arm_row,
)
from n3_idiom_retrieval import IdiomIndex

DEFAULT_CONFIG = BENCH_DIR / "model_config.local.json"
DEFAULT_RUNS_DIR = BENCH_DIR / "runs"
DEFAULT_SKILL_RUNTIME = RSI_DIR / "generated" / "stage4" / "train" / "skills.sqlite"
DEFAULT_SKILL_RELEASE = "typed-skills-5051bb3ca4587d98152375f9"


def _load_latest_jsonl(path: Path, *, skip_retryable: bool = True):
    out = {}
    with path.open(encoding="utf-8") as stream:
        next(stream, None)  # header
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            if skip_retryable and row.get("retryable"):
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


def select_pilot_cases(base_arms, base_scores, questions, *, sample_size: int, seed: int,
                       all_fallback: bool, dbs=None):
    """Select scorable fallback cases (balanced 50/50 wrong/right stratified by DB when sampled)."""
    fallback_wrong, fallback_right = [], []
    for cid in sorted(base_scores):
        sc = base_scores[cid]
        if sc.get("gold_error"):
            continue
        if dbs and questions[cid]["db_id"] not in dbs:
            continue
        ar = base_arms.get(cid)
        if not ar:
            continue
        if ar.get("compiled_applicable") and not ar.get("fallback"):
            continue  # compiled direct is unaffected by Stage-2 schema_context
        if _arm_ex(sc) == 0:
            fallback_wrong.append(cid)
        else:
            fallback_right.append(cid)

    if all_fallback or sample_size >= len(fallback_wrong) + len(fallback_right):
        selected = sorted(fallback_wrong + fallback_right)
        return selected, len(fallback_wrong), len(fallback_right)

    def stratified_pick(pool, k, rng):
        if k >= len(pool):
            return list(pool)
        by_db = defaultdict(list)
        for c in pool:
            by_db[questions[c]["db_id"]].append(c)
        picked = []
        remainders = []
        total = len(pool)
        for db in sorted(by_db):
            items = list(by_db[db])
            rng.shuffle(items)
            exact = k * len(items) / total
            take = int(exact)
            picked.extend(items[:take])
            if take < len(items):
                remainders.append((exact - take, db, items[take:]))
        remainders.sort(key=lambda x: (-x[0], x[1]))
        need = k - len(picked)
        idx = 0
        while need > 0 and remainders:
            _, _, left = remainders[idx % len(remainders)]
            if left:
                picked.append(left.pop(0))
                need -= 1
            idx += 1
            if idx > k * 10:
                break
        return sorted(picked)

    rng = random.Random(seed)
    half = sample_size // 2
    n_wrong = min(half, len(fallback_wrong))
    n_right = min(sample_size - n_wrong, len(fallback_right))
    if n_wrong + n_right < sample_size:
        n_wrong = min(sample_size - n_right, len(fallback_wrong))
    chosen = sorted(
        stratified_pick(fallback_wrong, n_wrong, rng)
        + stratified_pick(fallback_right, n_right, rng)
    )
    return chosen, len(fallback_wrong), len(fallback_right)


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


def summarize_pilot(selected, total_fb_wrong, total_fb_right, base_arms, base_scores,
                    pilot_arms, pilot_scores, questions):
    scored = [c for c in selected if c in pilot_scores and not pilot_scores[c].get("gold_error")]
    if not scored:
        print("[pilot] No scored cases yet.")
        return

    w_tot = w_fix = r_tot = r_reg = 0
    by_db = defaultdict(lambda: [0, 0, 0])  # N, 0->1, 1->0
    base_pt = base_ct = pilot_pt = pilot_ct = 0
    gained_ids, lost_ids = [], []

    for cid in scored:
        oex = _arm_ex(base_scores[cid])
        nex = _arm_ex(pilot_scores[cid])
        db = questions[cid]["db_id"]
        by_db[db][0] += 1
        if oex == 0:
            w_tot += 1
            if nex == 1:
                w_fix += 1
                by_db[db][1] += 1
                gained_ids.append((cid, db, questions[cid]["difficulty"]))
        else:
            r_tot += 1
            if nex == 0:
                r_reg += 1
                by_db[db][2] += 1
                lost_ids.append((cid, db, questions[cid]["difficulty"]))
        ba, pa = base_arms.get(cid, {}), pilot_arms.get(cid, {})
        base_pt += int(ba.get("prompt_tokens") or 0)
        base_ct += int(ba.get("completion_tokens") or 0)
        pilot_pt += int(pa.get("prompt_tokens") or 0)
        pilot_ct += int(pa.get("completion_tokens") or 0)

    n = len(scored)
    base_ok = r_tot
    pilot_ok = (r_tot - r_reg) + w_fix
    net = w_fix - r_reg
    p_val = _mcnemar_exact(w_fix, r_reg)

    print(f"\n================ Schema-Value Grounding Pilot Summary (N={n}/{len(selected)}) ================")
    print(f"Baseline GrainSQL on pilot : {base_ok:>3}/{n} = {base_ok / n * 100:6.2f}%")
    print(f"Pilot (+schema_context)    : {pilot_ok:>3}/{n} = {pilot_ok / n * 100:6.2f}%")
    print(f"Paired transitions         : 0->1 = {w_fix}/{w_tot} ({w_fix / max(1, w_tot) * 100:5.1f}%), "
          f"1->0 = {r_reg}/{r_tot} ({r_reg / max(1, r_tot) * 100:5.1f}%) | Net = {net:+d} (exact McNemar p={p_val:.4g})")

    # Unbiased stratified projection onto ALL fallback cases
    if w_tot and r_tot:
        exp_gain = (w_fix / w_tot) * total_fb_wrong
        exp_loss = (r_reg / r_tot) * total_fb_right
        exp_net = exp_gain - exp_loss
        base_full_ok = sum(_arm_ex(sc) for sc in base_scores.values() if not sc.get("gold_error"))
        base_full_n = sum(1 for sc in base_scores.values() if not sc.get("gold_error"))
        proj_ok = base_full_ok + exp_net
        print(f"Projected full-{base_full_n} impact : +{exp_gain:.1f} / -{exp_loss:.1f} = {exp_net:+.1f} cases "
              f"({base_full_ok / base_full_n * 100:.2f}% -> {proj_ok / base_full_n * 100:.2f}%)")

    print(f"Avg Tokens (pilot N={n})   : Baseline prompt={base_pt / n:.0f}, comp={base_ct / n:.0f} "
          f"| Pilot prompt={pilot_pt / n:.0f} ({(pilot_pt - base_pt) / n:+.0f}), comp={pilot_ct / n:.0f} ({(pilot_ct - base_ct) / n:+.0f})")

    print("\nBy Database:")
    print(f"  {'db_id':<26} {'N':>4} {'0->1':>5} {'1->0':>5} {'Net':>5}")
    for db, (cnt, g, l) in sorted(by_db.items()):
        print(f"  {db:<26} {cnt:>4} {g:>5} {l:>5} {g - l:>+5}")

    if gained_ids:
        print(f"\nFixed (0->1, {len(gained_ids)}): " + ", ".join(f"{c}({db})" for c, db, _ in gained_ids[:20]))
    if lost_ids:
        print(f"Regressed (1->0, {len(lost_ids)}): " + ", ".join(f"{c}({db})" for c, db, _ in lost_ids[:20]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--run-name", default="whu-deepseek-v4-flash-dev500",
                        help="Existing run folder containing grainsql/upstream.jsonl, arms.jsonl, scores.jsonl.")
    parser.add_argument("--pilot-dir-name", default="pilot_schema_context",
                        help="Isolated subdirectory under runs/<run-name>/ for pilot checkpoints.")
    parser.add_argument("--sample-size", type=int, default=100,
                        help="Balanced fallback sample size (50 wrong + 50 right, default 100).")
    parser.add_argument("--all-fallback", action="store_true",
                        help="Run on ALL scorable fallback cases instead of sampling 100.")
    parser.add_argument("--db", nargs="+", help="Optional database filter (e.g. --db card_games formula_1).")
    parser.add_argument("--seed", type=int, default=2024)
    parser.add_argument("--workers", type=int, default=8, choices=range(1, 33))
    parser.add_argument("--dry-run", action="store_true", help="Inspect selected cases offline (0 LLM calls).")
    parser.add_argument("--summarize-only", action="store_true", help="Print paired comparison from existing pilot logs.")
    args = parser.parse_args()

    run_dir = DEFAULT_RUNS_DIR / args.run_name
    base_gs_dir = run_dir / "grainsql"
    out_dir = run_dir / args.pilot_dir_name

    questions = load_questions()
    base_up = _load_latest_jsonl(base_gs_dir / "upstream.jsonl")
    base_arms = _load_latest_jsonl(base_gs_dir / "arms.jsonl")
    base_scores = _load_latest_jsonl(base_gs_dir / "scores.jsonl")

    dbs = set(args.db) if args.db else None
    selected, total_fb_wrong, total_fb_right = select_pilot_cases(
        base_arms, base_scores, questions,
        sample_size=args.sample_size, seed=args.seed,
        all_fallback=args.all_fallback, dbs=dbs,
    )
    sel_wrong = sum(1 for c in selected if _arm_ex(base_scores[c]) == 0)
    sel_right = len(selected) - sel_wrong

    if args.dry_run:
        by_db = defaultdict(lambda: [0, 0])
        for c in selected:
            by_db[questions[c]["db_id"]][0 if _arm_ex(base_scores[c]) == 0 else 1] += 1
        print(json.dumps({
            "run_dir": str(run_dir),
            "pilot_out_dir": str(out_dir),
            "total_fallback_pool": {"wrong": total_fb_wrong, "right": total_fb_right},
            "selected": {"total": len(selected), "wrong": sel_wrong, "right": sel_right},
            "by_db_wrong_right": {k: v for k, v in sorted(by_db.items())},
        }, ensure_ascii=False, indent=2))
        return 0

    config = ModelConfig.from_file(args.config)
    base_id = {
        "method": "grainsql_schema_context_pilot",
        "source_run": args.run_name,
        "selected_count": len(selected),
        "seed": args.seed,
        "all_fallback": args.all_fallback,
        "dbs": sorted(dbs) if dbs else None,
        "schema_context": True,
    }
    arms_journal = Journal(out_dir / "arms.jsonl", {**base_id, "stage": "arms"}, allow_identity_switch=True)
    scores_journal = Journal(out_dir / "scores.jsonl", {**base_id, "stage": "scores"}, allow_identity_switch=True)

    if args.summarize_only:
        pilot_arms = {cid: row for (cid, _), row in arms_journal.rows.items()}
        pilot_scores = {cid: row for (cid, _), row in scores_journal.rows.items()}
        summarize_pilot(selected, total_fb_wrong, total_fb_right, base_arms, base_scores,
                        pilot_arms, pilot_scores, questions)
        return 0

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
        schema_context=True,
    )
    for db_id in sorted({questions[c]["db_id"] for c in selected}):
        pilot.ensure_database(db_id)
    pilot.generate = crn_cache.wrap(gen_fn)

    pending = [cid for cid in selected if (cid, "ours_full") not in arms_journal.rows]
    print(
        f"[pilot] selected={len(selected)} (wrong={sel_wrong}, right={sel_right}) "
        f"done={len(selected) - len(pending)} pending={len(pending)} model={config.model}",
        flush=True,
    )
    if pending:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            def _on_done(_cid, fut):
                row = fut.result()
                arms_journal.add(row)
                if row.get("retryable"):
                    print(f"[pilot] {row['case_id']} retryable: {row.get('error')}", flush=True)
                else:
                    done_cnt = sum(1 for c in selected if (c, "ours_full") in arms_journal.rows)
                    if done_cnt % 5 == 0 or done_cnt == len(selected):
                        print(f"[pilot] arms {done_cnt}/{len(selected)} ({row['case_id']})", flush=True)

            _run_sliding_pool(
                pool, pending,
                lambda p, c: p.submit(arm_row, c, questions[c], "ours_full", pilot, base_up[c], crn_cache),
                stop, args.workers, _on_done,
            )
        if stop.is_set():
            raise RuntimeError("[pilot] paused due to provider error; re-run the same command to resume.")

    to_score = []
    for cid in selected:
        if (cid, "score") in scores_journal.rows:
            continue
        if (cid, "ours_full") in arms_journal.rows:
            sql = arms_journal.rows[(cid, "ours_full")].get("sql")
            q = questions[cid]
            to_score.append((cid, q["db_id"], q["difficulty"], q["SQL"], {"ours_full": sql} if sql else {}, {}, False))

    print(f"[pilot] scoring pending={len(to_score)}", flush=True)
    if to_score:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            for idx, (cid, res) in enumerate(pool.map(score_question, to_score), 1):
                scores_journal.add({"case_id": cid, "stage": "score", **res})
                if idx % 20 == 0 or idx == len(to_score):
                    print(f"[pilot] scored {idx}/{len(to_score)}", flush=True)

    pilot_arms = {cid: row for (cid, _), row in arms_journal.rows.items()}
    pilot_scores = {cid: row for (cid, _), row in scores_journal.rows.items()}
    summarize_pilot(selected, total_fb_wrong, total_fb_right, base_arms, base_scores,
                    pilot_arms, pilot_scores, questions)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
