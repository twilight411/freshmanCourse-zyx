"""Local single-question RSI Flow demo using the published N3 bundle."""

import argparse
from contextlib import closing
from datetime import date
import getpass
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import secrets
import sqlite3
import threading
from time import monotonic
import urllib.error
import urllib.request
from uuid import uuid4

import sqlglot
from sqlglot import exp

from memory_checks import check_selected_memory
from n3_memory import load_n3_memory, select_n3_memory
from sqlite_scoring import run_readonly


ROOT = Path(__file__).resolve().parents[3]
DB_ID = "debit_card_specializing"
TABLE = "transactions_1k"
DB_FOLDER = ROOT / "data" / "bird-dev" / "dev_databases" / DB_ID
DB_FILE = DB_FOLDER / f"{DB_ID}.sqlite"
DEFAULT_MODEL = "deepseek-flash"
PROVIDER = "https://uniapi.thingo.com.cn/v1/chat/completions"
PRICE_RULE = "L_DEBIT_TRANSACTION_UNIT_PRICE"
PRICE_FACT = "transaction_price_and_quantity_binding_verified"
COLUMNS = {"Date", "Amount", "Price"}
STAGES = ("N1", "N2", "N3", "N4", "N5", "N6")
WITHOUT_MEMORY = ("N1", "N2", "N4", "N5", "N6")
LABELS = ("理解题意", "查证据", "匹配记忆", "生成 SQL", "只读执行", "交付结果")


class DemoError(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Demo:
    def __init__(self, key, model):
        self.key = key
        self.model = model
        self.opener = urllib.request.build_opener(NoRedirect())
        self.bundle = load_n3_memory()
        with DB_FILE.open("rb") as stream:
            self.snapshot = hashlib.file_digest(stream, "sha256").hexdigest()
        rule = next(rule for rule in self.bundle["rules"] if rule["rule_id"] == PRICE_RULE)
        if self.snapshot != rule["scope"]["snapshot_sha256"]:
            raise DemoError("当前 SQLite 快照与 Price 规则的发布版本不符。")
        self.signing_key = secrets.token_bytes(32)
        self.lock = threading.Lock()
        self.runs = {}

    def llm(self, instruction, data):
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": instruction},
                {"role": "user", "content": json.dumps(data, ensure_ascii=False)},
            ],
            "thinking": {"type": "disabled"},
            "max_tokens": 1200,
            "temperature": 0,
        }
        request = urllib.request.Request(
            PROVIDER, json.dumps(payload).encode(), method="POST",
            headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"},
        )
        try:
            with self.opener.open(request, timeout=55) as response:
                answer = json.load(response)
            content = answer["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise ValueError
            content = content.strip()
            if content.startswith("```") and content.endswith("```"):
                content = content.split("\n", 1)[1].rsplit("\n", 1)[0]
            result = json.loads(content)
            if not isinstance(result, dict):
                raise ValueError
            return result
        except urllib.error.HTTPError as error:
            raise DemoError(f"模型网关返回 HTTP {error.code}。") from None
        except (urllib.error.URLError, TimeoutError):
            raise DemoError("模型网关连接失败或超时。") from None
        except (ValueError, IndexError, KeyError, TypeError):
            raise DemoError("模型没有返回可解析的 JSON 对象。") from None

    def reference(self, run_id, index):
        message = f"{run_id}.{index}"
        signature = hmac.new(self.signing_key, message.encode(), "sha256").hexdigest()
        return f"{message}.{signature}"

    def create(self, body):
        requested = body.get("stages", list(STAGES))
        if not isinstance(requested, list) or tuple(requested) not in (STAGES, WITHOUT_MEMORY):
            raise DemoError("流程阶段顺序不受支持。")
        stages = tuple(requested)
        value = body.get("date")
        if not isinstance(value, str) or len(value) != 10:
            raise DemoError("请选择有效的交易日期。")
        try:
            day = date.fromisoformat(value).isoformat()
        except ValueError:
            raise DemoError("请选择有效的交易日期。") from None
        run_id = uuid4().hex
        token = secrets.token_urlsafe(32)
        question = f"统计 {day} 当天交易样本的交易笔数和总实付金额。金额保留两位小数，无交易时两项均为 0。"
        with self.lock:
            # Bound retained demo runs while keeping in-flight runs intact.
            cutoff = monotonic() - 3600
            expired = [
                key for key, state in self.runs.items()
                if state["started"] < cutoff and not state["running"]
            ]
            for key in expired:
                del self.runs[key]
            self.runs[run_id] = {
                "token": token, "date": day, "question": question, "index": 0, "stages": stages,
                "started": monotonic(), "running": False, "failed": False, "records": {},
            }
        return {
            "run_id": run_id, "run_token": token, "envelope_ref": self.reference(run_id, 0),
            "question": question, "db_id": DB_ID, "model": self.model,
        }

    def stage(self, run_id, stage, key, token, reference):
        if stage not in STAGES or not key or not isinstance(reference, str):
            return 400, {"error": "阶段请求格式不正确。"}
        stage_number = STAGES.index(stage)
        with self.lock:
            state = self.runs.get(run_id)
            if state is None or not secrets.compare_digest(state["token"], token):
                return 403, {"error": "运行凭证无效。"}
            if stage not in state["stages"]:
                return 409, {"error": "当前编排没有启用该阶段。"}
            index = state["stages"].index(stage)
            if not secrets.compare_digest(reference, self.reference(run_id, index)):
                return 409, {"error": "阶段运行引用无效。"}
            record = state["records"].get((stage, key))
            if record is not None:
                return 200, record
            if state["index"] != index or state["running"]:
                return 409, {"error": "阶段正在处理或已推进。"}
            state["running"] = True

        started = monotonic()
        status = "done"
        try:
            if state["failed"] and stage != "N6":
                status, details = "skipped", {"message": "保留前序失败，跳过当前阶段。"}
            else:
                details = getattr(self, f"stage_{stage_number + 1}")(state)
        except DemoError as error:
            status, details = "failed", {"message": str(error)}
        except Exception:
            status, details = "failed", {"message": "本地阶段异常，请检查快照与运行依赖。"}

        record = {
            "envelope_ref": self.reference(run_id, index + 1),
            "step": {
                "id": stage, "label": LABELS[stage_number], "status": status,
                "duration_ms": round((monotonic() - started) * 1000), "details": details,
            },
        }
        with self.lock:
            state[stage] = details
            state["failed"] |= status == "failed"
            state["index"] += 1
            state["records"][(stage, key)] = record
            state["running"] = False
        return 200, record

    def stage_1(self, state):
        plan = self.llm(
            "你是 SQLite 查询规划器。只返回 JSON，不写 SQL。字段 date、table、count_transactions、"
            "measure。交易笔数要求对应 count_transactions=true。measure 从 total_transaction_amount 和 "
            "unit_price 中选一个。日期用 YYYY-MM-DD，表名从给定 schema 选择。",
            {"question": state["question"], "schema": f"{TABLE}(Date TEXT, Amount INTEGER, Price REAL)"},
        )
        expected = {
            "date": state["date"], "table": TABLE, "count_transactions": True,
            "measure": "total_transaction_amount",
        }
        if plan != expected or plan["count_transactions"] is not True:
            raise DemoError("模型计划与演示题的日期、表或计量口径不符。")
        return {
            "plan": plan,
            "decisions": [{
                "decision_id": "total_paid", "operation": "transaction_amount",
                "column": f"{TABLE}.Price", "measure": plan["measure"],
                "aggregate": "sum", "input_grain": "transaction",
            }],
        }

    def connect(self):
        db = sqlite3.connect(f"{DB_FILE.as_uri()}?mode=ro", uri=True, timeout=2)
        db.execute("PRAGMA query_only = ON")
        return db

    def stage_2(self, state):
        dictionary = (DB_FOLDER / "database_description" / f"{TABLE}.csv").read_text(encoding="utf-8-sig")
        if "total price = Amount x Price" not in dictionary:
            raise DemoError("数据字典没有证实 Price 和 Amount 的金额口径。")
        with closing(self.connect()) as db:
            columns = {row[1] for row in db.execute("PRAGMA table_info(transactions_1k)")}
            if not COLUMNS.issubset(columns):
                raise DemoError("SQLite 快照缺少演示所需字段。")
            count = db.execute(
                "SELECT COUNT(*) FROM transactions_1k WHERE Date = ?", (state["date"],),
            ).fetchone()[0]
        return {
            "description": "数据字典确认 Price 是单价，Amount 是数量。",
            "sample_count": count,
            "snapshot_sha256": self.snapshot,
            "evidence": [{
                "decision_id": "total_paid", "fact": PRICE_FACT,
                "status": "verified", "evidence_id": "price-dictionary-and-schema",
            }],
        }

    def stage_3(self, state):
        decision = select_n3_memory(
            self.bundle, dialect="sqlite", db_id=DB_ID, snapshot_sha256=self.snapshot,
            decisions=state["N1"]["decisions"], evidence=state["N2"]["evidence"],
        )
        if PRICE_RULE not in {rule["rule_id"] for rule in decision["active_rules"]}:
            raise DemoError("N3 未匹配到已验证的 Price 规则。")
        return decision

    def stage_4(self, state):
        memory = state.get("N3", {"active_rules": []})
        guidance = "金额表达式使用已触发 Memory 的业务口径。" if memory["active_rules"] else ""
        answer = self.llm(
            "生成一条演示题 SQLite 查询。只返回一个 JSON 对象，唯一字段为 sql。"
            "只能用给定表，对原始 Date 作精确等值过滤，无 JOIN、CTE、分组或子查询。"
            "SELECT 第一列是 COUNT(*) AS transaction_count。第二列聚合同笔交易的金额，"
            "按 ROUND(COALESCE(SUM(金额表达式), 0), 2) AS total_paid 的结构。"
            + guidance,
            {
                "question": state["question"], "schema": f"{TABLE}(Date, Amount, Price)",
                "plan": state["N1"]["plan"],
                "memory": [rule["guidance"] for rule in memory["active_rules"]],
            },
        )
        sql = answer.get("sql")
        if not isinstance(sql, str) or len(sql) > 1500:
            raise DemoError("SQL 输出缺失或超过演示允许的长度。")
        for finding in check_selected_memory(sql, memory):
            if finding["status"] != "ok":
                raise DemoError(f"SQL 的 Memory 约束未通过：{finding['code']}。")
        validate_sql(sql, state["date"])
        return {"sql": sql.strip(), "validation": "通过日期、输出列和逐笔金额口径的 AST 检查。"}

    def stage_5(self, state):
        sql = state["N4"]["sql"]
        result = run_readonly(
            DB_FILE, sql, tables={TABLE}, columns={TABLE: COLUMNS},
            functions={"count", "sum", "coalesce", "round"}, timeout=4, row_limit=1,
        )
        if result["status"] != "ok":
            raise DemoError(f"模型 SQL 未通过只读执行：{result['code']}。")

        # Independent local smoke check. No reference benchmark SQL is used.
        reference = run_readonly(
            DB_FILE, "SELECT Amount, Price FROM transactions_1k WHERE Date = ?",
            tables={TABLE}, columns={TABLE: COLUMNS},
            parameters=(state["date"],), timeout=4, row_limit=1000,
        )
        if reference["status"] != "ok":
            raise DemoError(f"本地参考核验查询失败：{reference['code']}。")
        values = reference["rows"]
        actual = result["rows"][0] if result["rows"] else None
        expected_total = math.fsum(amount * price for amount, price in values if amount is not None and price is not None)
        if actual is None or actual[0] != len(values) or not math.isclose(actual[1], expected_total, rel_tol=0, abs_tol=0.00501):
            raise DemoError("生成 SQL 的结果与独立逐笔金额核对不一致。")
        return {
            "columns": ["transaction_count", "total_paid"], "rows": [list(actual)],
            "verified": True, "description": "与 Python 按同日逐笔累加的结果一致。",
        }

    def stage_6(self, state):
        if state["failed"]:
            return {"status": "blocked", "deliverable_sql": None, "repair_enabled": False}
        return {
            "status": "verified", "deliverable_sql": state["N4"]["sql"],
            "repair_enabled": False, "result": state["N5"],
        }


def validate_sql(sql, day):
    """Accept the specific two-metric demo contract before touching SQLite."""
    try:
        statements = sqlglot.parse(sql, read="sqlite")
    except sqlglot.errors.ParseError:
        raise DemoError("SQL 无法按 SQLite 方言解析。") from None
    if len(statements) != 1 or not isinstance(statements[0], exp.Select):
        raise DemoError("仅接受一条符合演示契约的 SELECT。")

    query = statements[0]
    # Ignore quoting and compatible qualification for this single-table query.
    for identifier in query.find_all(exp.Identifier):
        identifier.set("this", identifier.name.lower())
        identifier.set("quoted", False)
    source = query.args.get("from_")
    table = source.this if source else None
    if not isinstance(table, exp.Table) or table.name != TABLE or table.db or table.catalog:
        raise DemoError("SQL 没有使用允许的交易样本表。")
    qualifier = table.alias_or_name
    for column in query.find_all(exp.Column):
        if column.table not in {"", qualifier} or column.catalog or column.db:
            raise DemoError("SQL 使用了无效的列限定名。")
        column.set("table", None)
    table.set("alias", None)

    # Compare complete parsed queries to avoid accepting an extra predicate,
    # a changed denominator, or a second statement on the allowed table.
    for amount in ("amount * price", "price * amount"):
        for predicate in (f"date = '{day}'", f"'{day}' = date"):
            expected = sqlglot.parse_one(
                "SELECT count(*) AS transaction_count, "
                f"round(coalesce(sum({amount}), 0), 2) AS total_paid FROM {TABLE} WHERE {predicate}",
                read="sqlite",
            )
            if query == expected:
                return
    raise DemoError("SQL 未满足日期、交易笔数和逐笔实付金额的演示契约。")


def make_handler(demo):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, status, content):
            raw = json.dumps(content, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path == "/health":
                self.reply(200, {"model": demo.model, "bundle_version": demo.bundle["bundle_version"]})
            else:
                self.reply(404, {"error": "未找到本地接口。"})

        def do_POST(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 6000:
                    raise ValueError
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError
            except (ValueError, UnicodeError):
                self.reply(400, {"error": "请求格式不正确。"})
                return
            parts = self.path.strip("/").split("/")
            if parts == ["runs"]:
                try:
                    self.reply(201, demo.create(body))
                except DemoError as error:
                    self.reply(400, {"error": str(error)})
            elif len(parts) == 4 and parts[0] == "runs" and parts[2] == "stages":
                auth = self.headers.get("Authorization", "").removeprefix("Bearer ")
                result = demo.stage(parts[1], parts[3], self.headers.get("Idempotency-Key"), auth, body.get("envelope_ref"))
                self.reply(*result)
            else:
                self.reply(404, {"error": "未找到本地接口。"})

    return Handler


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args()
    api_key = os.environ.get("RSI_LLM_API_KEY") or getpass.getpass("Provider API key: ")
    if not api_key.strip():
        parser.error("Provider API key is required")
    service = Demo(api_key.strip(), args.model)
    with ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(service)) as server:
        print(f"RSI Memory Demo available on 127.0.0.1:{args.port}, model={args.model}", flush=True)
        server.serve_forever()
