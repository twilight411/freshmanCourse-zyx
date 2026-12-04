"""Run the historical N1–N6 BIRD Dev workflow with OpenAI GPT-6 Luna."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from functools import partial
import getpass
from http.client import IncompleteRead
import json
from pathlib import Path
from threading import Event
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

from bird_dev2024_ceiling import TIMEOUT as SQL_TIMEOUT, score_question
from bird_dev2024_n0_full import load_rows, write_json
from bird_dev2024_n1_experiment import AUDIT, DEV, load_questions
from bird_dev2024_n2_replay import sqlite_hash
from bird_dev2024_schema_memory_off import SchemaMemoryOff
from bird_dev2024_thinking_all import BUDGETS_ALL, TIMEOUT
from bird_dev2024_thinking_control import THINKING, run_workflow
from bird_dev2024_workflow_ex import sha256
from bird_dev_batch import STAGES
from demo_server import NoRedirect


MODEL = "gpt-6-luna"
URL = "https://api.openai.com/v1/chat/completions"
ARM = "M1"
SETTINGS = {"model": MODEL, "reasoning_effort": THINKING["reasoning_effort"], "store": False}
TERMINAL = {"done", "failed", "skipped"}
PILOT = {"D24-0000", "D24-0366", "D24-0868"}
BASE_SCORE = AUDIT / "bird_dev2024_n3_off_1534_ex.json"


def call_once(key, data):
    request = Request(URL, json.dumps(data).encode("utf-8"), method="POST", headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json",
    })
    try:
        with build_opener(NoRedirect()).open(request, timeout=TIMEOUT) as response:
            payload = json.load(response)
        choice = payload["choices"][0]
        content = choice["message"].get("content")
        reason = choice["finish_reason"]
        if content is None and reason in {"length", "content_filter"}:
            content = ""
        if not isinstance(content, str) or not isinstance(payload.get("model"), str):
            raise ValueError("Nontext or unlabelled provider response")
        if payload["model"] != MODEL and not payload["model"].startswith(MODEL + "-"):
            return {"status": "unexpected_model", "reported_model": payload["model"]}
        return {"status": "response", "content": content, "finish_reason": reason,
                "reported_model": payload["model"], "usage": payload.get("usage")}
    except HTTPError as error:
        with error:
            try:
                code = (json.load(error).get("error") or {}).get("code")
            except (ValueError, TypeError, AttributeError, OSError, IncompleteRead):
                code = None
        return {"status": "http_error", "http_status": error.code, "provider_code": code}
    except (URLError, TimeoutError, ConnectionError, IncompleteRead):
        return {"status": "transport_error"}
    except (ValueError, IndexError, KeyError, TypeError, AttributeError):
        return {"status": "invalid_provider_response"}


def generate(stop, key, prompt, question, schema, grounding):
    source = {"question": question["question"], "question_evidence": question.get("evidence") or "",
              "schema": schema, **(grounding or {})}
    messages = [{"role": "system", "content": prompt},
                {"role": "user", "content": json.dumps(source, ensure_ascii=False)}]
    attempts = []
    for budget in BUDGETS_ALL:
        for retry in range(3):
            item = ({"status": "provider_stopped"} if stop.is_set() else
                    call_once(key, {**SETTINGS, "messages": messages, "max_completion_tokens": budget}))
            attempts.append({"max_completion_tokens": budget, **{
                key: item[key] for key in ("status", "finish_reason", "usage", "http_status", "provider_code",
                                           "reported_model") if key in item
            }})
            http = item.get("http_status", 0)
            if (item["status"] == "unexpected_model" or http in (400, 401, 403, 404)
                    or item.get("provider_code") in {"insufficient_quota", "billing_hard_limit_reached"}):
                stop.set()
            transient = item["status"] in {"transport_error", "invalid_provider_response"} or http in (408, 429) or http >= 500
            if stop.is_set() or not transient or retry == 2:
                break
            sleep(2 ** (retry + 1))
        if item.get("finish_reason") != "length":
            break
    return {**item, "generation_attempts": attempts}


def provider_failure(node):
    for attempt in (node, *node.get("attempts", [])):
        if any(item["status"] != "response" for item in attempt.get("generation_attempts", [])[-1:]):
            return True
    return False


class LunaReplay(SchemaMemoryOff):
    def __init__(self, key, output, questions, identity, *, cached=None):
        self.stop = Event()
        self.generate = partial(generate, self.stop)
        self.pilot = False
        super().__init__(key, output, questions, cached or {}, identity)
        self.state.update(model=MODEL, thinking_settings=SETTINGS, cohort="BIRD Dev 2024, 1534 questions",
                          created_at=self.state.get("created_at") or datetime.now(timezone.utc).isoformat())
        self.save()

    def progress(self):
        progress = super().progress()
        if self.pilot:
            progress["cases"] = [row for row in progress["cases"] if row["book_id"] in PILOT]
        return progress

    def retry_failed_requests(self):
        count = 0
        for case in self.state["cases"].values():
            chain = case[ARM]
            for stage in ("N1", "N4"):
                if provider_failure(chain.get(stage, {})):
                    for downstream in STAGES[STAGES.index(stage):]:
                        chain.pop(downstream, None)
                    count += 1
                    break
        if count:
            self.save()
            # DevReplay replays events after the checkpoint, so start a fresh journal segment.
            self.journal.replace(self.journal.with_name(self.journal.name + "." + datetime.now().strftime("%Y%m%d%H%M%S%f")))
        return count


def score(trace, questions, output, workers):
    journal = output.with_suffix(".events.jsonl")
    rows = load_rows(journal, trace["created_at"])
    legacy = json.loads(BASE_SCORE.read_bytes())["cases"]
    cases = trace["cases"]
    if legacy.keys() != cases.keys() or rows.keys() - cases.keys():
        raise ValueError("Score and experiment cases do not match")

    def inputs():
        for case_id, case in cases.items():
            if case_id in rows:
                continue
            q, chain = questions[case_id], case[ARM]
            n4 = chain.get("N4", {})
            selected = chain.get("N5", {}).get("effective_sql") or n4.get("sql")
            sqls = {ARM: selected} if n4.get("status") == "done" else {}
            yield case_id, q["db_id"], q["difficulty"], q["SQL"], sqls, {}, False

    with ProcessPoolExecutor(max_workers=workers) as pool, journal.open("a", encoding="utf-8") as stream:
        for case_id, result in pool.map(score_question, inputs()):
            chain = cases[case_id][ARM]
            n4 = chain.get("N4", {})
            candidate = result["candidates"].get(ARM, {})
            first_failed = next((stage for stage in STAGES if chain.get(stage, {}).get("status") == "failed"), None)
            selected = chain.get("N5", {}).get("effective_sql") or n4.get("sql")
            row = {"case_id": case_id, **result, "sql": selected, "ex": candidate.get("ex", 0),
                   "deepseek_legacy_ex": legacy[case_id]["ex"]["n3_on"],
                   "delivery_status": chain["N6"]["status"], "first_failed_stage": first_failed,
                   "workflow_error": chain[first_failed].get("error") if first_failed else None}
            rows[case_id] = row
            print(json.dumps(row, ensure_ascii=False), file=stream, flush=True)
            if len(rows) % 50 == 0 or len(rows) == len(cases):
                print(f"Scored {len(rows)}/{len(cases)}", flush=True)
    summary = Counter()
    by_db, by_difficulty, transitions = {}, {}, Counter()
    for row in rows.values():
        summary.update(questions=1, ex=row["ex"], has_sql=int(bool(row["sql"])),
                       delivered=int(row["delivery_status"] == "done"), gold_errors=int(bool(row["gold_error"])),
                       deepseek_legacy_ex=row["deepseek_legacy_ex"])
        transitions[f"{row['deepseek_legacy_ex']}->{row['ex']}"] += 1
        for field, group in [("db_id", by_db), ("difficulty", by_difficulty)]:
            group.setdefault(row[field], Counter()).update(questions=1, ex=row["ex"])
    report = {"model": MODEL, "experiment": trace["experiment"], "metric": "BIRD SQLite exact set EX",
              "timeout_seconds": SQL_TIMEOUT, "summary": summary, "transitions_vs_deepseek_legacy": transitions,
              "by_db": by_db, "by_difficulty": by_difficulty, "cases": {cid: rows[cid] for cid in cases}}
    write_json(output, report)
    print(json.dumps({"summary": summary, "transitions": transitions}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stem", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=48, choices=range(1, 65))
    parser.add_argument("--score-workers", type=int, default=6, choices=range(1, 13))
    args = parser.parse_args()
    trace, scores = (args.stem.with_suffix(suffix) for suffix in (".trace.json", ".ex.json"))
    questions = load_questions()
    identity = {"model": MODEL, "endpoint": URL, "settings": SETTINGS, "dataset_sha256": sha256(DEV),
                "n1_schema_memory": False, "n3_memory": True, "n0": False, "reflection": False,
                "thinking_stages": ["N1", "N4"], "generation_budgets": list(BUDGETS_ALL)}
    if scores.exists():
        parser.error("This experiment is already scored")
    key = getpass.getpass("OpenAI credential: ").strip()
    if not key:
        parser.error("API credential required")
    batch = LunaReplay(key, trace, questions, identity)
    resumed = batch.retry_failed_requests()
    if resumed:
        print(f"Retrying {resumed} provider-interrupted questions", flush=True)
    timeout_ms = 2 * len(BUDGETS_ALL) * 3 * TIMEOUT * 1000 + 45000
    batch.pilot = True
    run_workflow(batch, 3, stage_timeout_ms=timeout_ms)
    pilots = [batch.state["cases"][case_id][ARM] for case_id in PILOT]
    if batch.stop.is_set() or not any(chain.get("N6", {}).get("status") == "done" for chain in pilots):
        parser.error("The three-question pilot did not complete end-to-end. Inspect the trace before scaling.")
    batch.pilot = False
    run_workflow(batch, args.workers, stage_timeout_ms=timeout_ms)
    chains = [case[ARM] for case in batch.state["cases"].values()]
    if (any(chain.get("N6", {}).get("status") not in TERMINAL for chain in chains)
            or any(provider_failure(chain.get(stage, {})) for chain in chains for stage in ("N1", "N4"))):
        parser.error("Workflow has unfinished questions or provider failures. Resume the same experiment before scoring.")
    if any(sqlite_hash(path) != digest for path, digest, _, _ in batch.snapshots.values()):
        parser.error("The SQLite snapshot changed during generation")
    score(batch.state, questions, scores, args.score_workers)


if __name__ == "__main__":
    main()
