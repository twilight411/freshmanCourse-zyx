"""Run the N0 workflow once on BIRD Dev 2024 and score the final SQL."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from getpass import getpass
import json
import os
from pathlib import Path
import sqlite3
from threading import Event, Lock, Thread
from time import monotonic, sleep

from bird_dev2024_ceiling import TIMEOUT, score_question
from bird_dev2024_n1_experiment import load_questions
from bird_dev2024_thinking_all import generate
from n0_experiment_replay import (
    DEFAULT_DB_VERSION,
    DEFAULT_RELEASE_ID,
    DEFAULT_RUNTIME_DB,
    N1_N0_ADDENDUM,
    SHARED_N4_PROMPT,
    N4_N0_ADDENDUM,
    STAGES,
    PairedN0ExperimentReplay,
    run_n0_paired_flow,
)


GENERATED = Path(__file__).resolve().parent / "generated"
ARM = "with_n0"
TERMINAL = {"done", "failed", "skipped"}


def was_provider_denied(node):
    attempts = node.get("attempts") or []
    last = attempts[-1] if attempts else node
    requests = last.get("generation_attempts") or []
    return bool(requests and requests[-1].get("http_status") == 403)


class PacedGenerator:
    def __init__(self, requests_per_second):
        self.interval = 1 / requests_per_second
        self.next_request = 0.0
        self.pause_until = 0.0
        self.lock = Lock()

    def reserve(self):
        while True:
            with self.lock:
                now = monotonic()
                wait = max(self.next_request, self.pause_until) - now
                if wait <= 0:
                    self.next_request = now + self.interval
                    return
            sleep(min(wait, 1.0))

    def __call__(self, *args, **kwargs):
        for _ in range(2):
            self.reserve()
            response = generate(*args, **kwargs)
            if response.get("http_status") != 403:
                return response
            with self.lock:
                now = monotonic()
                if self.pause_until <= now:
                    print("Model endpoint returned HTTP 403; cooling down before retry.", flush=True)
                self.pause_until = now + 65
        return response


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


class FullN0Replay(PairedN0ExperimentReplay):
    def __init__(self, key, trace_path, *, cohort, generate_fn=None):
        self.initializing = True
        options = {"generate_fn": generate_fn} if generate_fn is not None else {}
        super().__init__(key, trace_path, cohort=cohort, **options)
        self.arms = (ARM,)
        self.state["arms"] = [ARM]
        self.state.pop("fresh_n1_n2_both_arms")
        self.state["fresh_n1_n2"] = True
        self.state["prompt_text"] = {
            "n0": self.n0_prompt,
            "n1": self.n1_prompt + N1_N0_ADDENDUM,
            "n4": SHARED_N4_PROMPT + N4_N0_ADDENDUM,
        }
        for case in self.state["cases"].values():
            del case["no_n0"]

        if self.output.exists():
            self.restore(read_json(self.output))
        elif self.journal.exists():
            raise ValueError("Stage journal exists without a matching full-run trace")
        self.initializing = False
        self.save()

    def save(self, *args):
        if not self.initializing:
            super().save(*args)

    def restore(self, saved):
        expected = self.state
        for field in ("arms", "stages", "cohort", "model", "release_id", "db_version", "bundle_version",
                      "thinking_settings", "generation_budgets", "n4_max_attempts", "prompt_text"):
            if saved.get(field) != expected[field]:
                raise ValueError(f"Full-run trace has different {field}")

        cases = saved["cases"]
        if cases.keys() != self.questions.keys():
            raise ValueError("Full-run trace has different cases")
        if self.journal.exists():
            with self.journal.open(encoding="utf-8") as stream:
                for line in stream:
                    event = json.loads(line)
                    if event["arm"] != ARM or event["stage"] not in STAGES:
                        raise ValueError("Unexpected stage event in full-run journal")
                    chain = cases[event["book"]][ARM]
                    if event.get("reset_from_provider_denial"):
                        for stage in STAGES[STAGES.index(event["stage"]):]:
                            chain.pop(stage, None)
                    else:
                        chain[event["stage"]] = event["value"]

        for case_id, case in cases.items():
            q = self.questions[case_id]
            if any(case[k] != q[k] for k in ("db_id", "question", "evidence")):
                raise ValueError(f"BIRD input changed for {case_id}")
            chain = case[ARM]
            for stage, node in list(chain.items()):
                if node["status"] == "running":
                    del chain[stage]
            n2 = chain.get("N2", {})
            if n2.get("status") == "done" and n2.get("snapshot_sha256") != self.snapshots[q["db_id"]][1]:
                raise ValueError(f"SQLite snapshot changed for {case_id}")
        self.state = saved

    def clear_provider_rejections(self):
        restarted = Counter()
        with self.journal.open("a", encoding="utf-8") as stream:
            for case_id, case in self.state["cases"].items():
                chain = case[ARM]
                if chain.get("N4", {}).get("sql"):
                    continue
                blocked = next((stage for stage in ("N0", "N1", "N4")
                                if was_provider_denied(chain.get(stage, {}))), None)
                if blocked:
                    event = {"book": case_id, "arm": ARM, "stage": blocked,
                             "reset_from_provider_denial": True}
                    print(json.dumps(event), file=stream, flush=True)
                    for stage in STAGES[STAGES.index(blocked):]:
                        chain.pop(stage, None)
                    restarted[blocked] += 1
        self.save()
        return restarted


def progress(batch):
    with batch.lock:
        chains = [case[ARM] for case in batch.state["cases"].values()]
        stage_counts = {
            stage: dict(Counter(chain[stage]["status"] for chain in chains if stage in chain))
            for stage in STAGES
        }
        return {
            "denominator": len(chains),
            "terminal": sum(chain.get("N6", {}).get("status") in TERMINAL for chain in chains),
            "has_sql": sum(bool(chain.get("N4", {}).get("sql")) for chain in chains),
            "delivered": sum(chain.get("N6", {}).get("status") == "done" for chain in chains),
            "stages": stage_counts,
        }


def monitor(batch, stop, path):
    while not stop.wait(10):
        write_json(path, {"phase": "generating", **progress(batch)})


def load_rows(path, run_created_at):
    if not path.exists():
        with path.open("x", encoding="utf-8") as stream:
            print(json.dumps({"created_at": run_created_at}), file=stream)
        return {}
    with path.open(encoding="utf-8") as stream:
        if json.loads(next(stream))["created_at"] != run_created_at:
            raise ValueError("Score journal belongs to another generation run")
        return {row["case_id"]: row for line in stream if (row := json.loads(line))}


def score_full(trace, questions, score_path, progress_path, workers):
    score_path.parent.mkdir(parents=True, exist_ok=True)
    journal = score_path.with_suffix(".events.jsonl")
    rows = load_rows(journal, trace["created_at"])
    cases = trace["cases"]
    if set(rows) - set(cases):
        raise ValueError("Score journal contains cases from another cohort")

    def inputs():
        for case_id, case in cases.items():
            q = questions[case_id]
            chain = case[ARM]
            if chain.get("N6", {}).get("status") not in TERMINAL:
                raise ValueError(f"Unfinished workflow for {case_id}")
            if case_id not in rows:
                n4 = chain.get("N4", {})
                sqls = {ARM: n4["sql"]} if n4.get("status") == "done" else {}
                yield case_id, q["db_id"], q["difficulty"], q["SQL"], sqls, {}, False

    total = len(cases)
    write_json(progress_path, {"phase": "scoring", "denominator": total, "terminal": total, "scored": len(rows)})
    with ProcessPoolExecutor(max_workers=workers) as pool, journal.open("a", encoding="utf-8") as stream:
        for case_id, scored in pool.map(score_question, inputs()):
            case = cases[case_id]
            chain = case[ARM]
            n0, n4, n5 = (chain.get(s, {}) for s in ("N0", "N4", "N5"))
            result = scored["candidates"].get(ARM, {})
            first_failure = next((s for s in STAGES if chain.get(s, {}).get("status") == "failed"), None)
            row = {
                "case_id": case_id, "db_id": case["db_id"], "question": case["question"],
                "difficulty": scored["difficulty"], "sql": n4.get("sql"), "ex": result.get("ex", 0),
                "execution_error": result.get("execution_error"), "seconds": result.get("seconds"),
                "gold_error": scored["gold_error"], "gold_seconds": scored["gold_seconds"],
                "n0_degraded_reason": n0.get("degraded_reason"), "n0_issues": n0.get("issues", []),
                "n0_interpretations": len((n0.get("intent") or {}).get("interpretations", [])),
                "n4_attempts": len(n4.get("attempts", [])), "delivery_status": chain["N6"]["status"],
                "n5_error": n5.get("error"), "first_failed_stage": first_failure,
                "workflow_error": chain[first_failure].get("error") if first_failure else None,
            }
            rows[case_id] = row
            print(json.dumps(row, ensure_ascii=False, allow_nan=False), file=stream, flush=True)
            if len(rows) % 25 == 0 or len(rows) == total:
                write_json(progress_path, {"phase": "scoring", "denominator": total, "terminal": total, "scored": len(rows)})
                print(f"Scored {len(rows)}/{total}", flush=True)

    by_db, by_difficulty = {}, {}
    summary = Counter()
    for row in rows.values():
        summary.update(questions=1, ex=row["ex"], has_sql=int(bool(row["sql"])),
                       delivered=int(row["delivery_status"] == "done"),
                       n0_degraded=int(bool(row["n0_degraded_reason"])),
                       n0_multiple_interpretations=int(row["n0_interpretations"] > 1),
                       n4_retried=int(row["n4_attempts"] > 1),
                       execution_timeouts=int(row["execution_error"] in {"SQLITE_INTERRUPT", "DEADLINE_EXCEEDED"}),
                       gold_errors=int(bool(row["gold_error"])))
        if row["first_failed_stage"]:
            summary[f"first_failed_at_{row['first_failed_stage']}"] += 1
        for field, group in (("db_id", by_db), ("difficulty", by_difficulty)):
            group.setdefault(row[field], Counter()).update(questions=1, ex=row["ex"])

    report = {"model": trace["model"], "release_id": trace["release_id"], "db_version": trace["db_version"],
              "metric": "BIRD SQLite exact set EX", "timeout_seconds": TIMEOUT,
              "summary": dict(summary), "by_db": by_db, "by_difficulty": by_difficulty,
              "cases": {case_id: rows[case_id] for case_id in cases}}
    write_json(score_path, report)
    write_json(progress_path, {"phase": "done", "denominator": total, "terminal": total, "scored": total,
                               "summary": summary})
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", type=Path, default=GENERATED / "bird_dev2024_with_n0_1534_trace.json")
    parser.add_argument("--score", type=Path, default=GENERATED / "bird_dev2024_with_n0_1534_ex.json")
    parser.add_argument("--progress", type=Path, default=GENERATED / "bird_dev2024_with_n0_1534_progress.json")
    parser.add_argument("--workers", default=40, type=int, choices=range(1, 65))
    parser.add_argument("--requests-per-second", default=2.0, type=float)
    parser.add_argument("--score-workers", default=8, type=int, choices=range(1, 17))
    parser.add_argument("--score-only", action="store_true")
    parser.add_argument("--retry-provider-rejected", action="store_true")
    args = parser.parse_args()
    questions = load_questions()

    if not args.score_only:
        if not 0 < args.requests_per_second <= 10:
            parser.error("--requests-per-second must be between 0 and 10")
        uri = DEFAULT_RUNTIME_DB.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as conn:
            release = conn.execute("SELECT channel, status, db_version FROM release_manifest WHERE release_id = ?",
                                   (DEFAULT_RELEASE_ID,)).fetchone()
        if release != ("shadow_only", "shadow_ready", DEFAULT_DB_VERSION):
            parser.error("Pinned BM25 release is unavailable")
        key = os.environ.get("THINGO_API_KEY", "").strip() or getpass("Thingo API key: ").strip()
        if not key:
            parser.error("API key is required")
        batch = FullN0Replay(key, args.trace, cohort=questions, generate_fn=PacedGenerator(args.requests_per_second))
        if args.retry_provider_rejected:
            print("Resuming provider-rejected stages:", dict(batch.clear_provider_rejections()), flush=True)
        write_json(args.progress, {"phase": "generating", **progress(batch)})
        finished = Event()
        watcher = Thread(target=monitor, args=(batch, finished, args.progress), daemon=True)
        watcher.start()
        try:
            run_n0_paired_flow(batch, args.workers, stage_timeout_ms=1_500_000)
        finally:
            finished.set()
            watcher.join()

    trace = read_json(args.trace)
    if trace["arms"] != [ARM] or list(trace["cases"]) != list(questions):
        parser.error("Scoring requires the full 1534-case, N0-on trace")
    rejected = sum(
        not case[ARM].get("N4", {}).get("sql")
        and any(was_provider_denied(case[ARM].get(stage, {})) for stage in ("N0", "N1", "N4"))
        for case in trace["cases"].values()
    )
    if rejected:
        parser.error(f"{rejected} cases still have provider rejection; resume before computing full EX")
    report = score_full(trace, questions, args.score, args.progress, args.score_workers)
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
