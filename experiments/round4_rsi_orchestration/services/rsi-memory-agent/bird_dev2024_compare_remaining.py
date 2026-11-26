"""Compare the three SQL versions on currently unrecovered, unmarked Dev cases."""

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from html import escape
import json
from pathlib import Path

import sqlglot

from bird_dev2024_ceiling import score_question
from bird_dev2024_n1_experiment import AUDIT, load_questions
from bird_dev2024_n1_score import load_catalog
from bird_dev2024_unrecovered_audit import MANUAL, archive_records, differences
from bird_dev2024_workflow_ex import sha256


NOTES = {
    "D24-0868": "赛事绑定保持正确。这轮只加 DISTINCT，仍输出 location、lat、lng 三列。随题证据要求 lat、lng 两列。去重不能修复输出契约。",
    "D24-1259": "两轮都用了正确的 RA，但选的是 Examination.Diagnosis。按患者级病名应使用 Patient.Diagnosis；额外 JOIN Examination 还改变了可返回的患者集合。",
    "D24-1472": "这轮补了按客户 SUM 年消费，却仍漏了 Segment = 'LAM'。实际选中的 38175 属于 SME，全年消费 -6630.31。LAM 组唯一最小是 47273，全年 0.74。",
    "D24-1487": "年度规则误触发。题目明确限定 201310，符合 LAM+EUR 的 244 个客户各有一条当月记录，无需年度 SUM。同时，两次候选 SQL 都漏了 LAM。",
    "D24-0858": "N2 将数值转文本做等值探针，'1' 零命中，实际数值条件 points=1 有 913 行。SQL 又错误返回举办地 circuits.country，题目问车队归属。",
    "D24-0950": "同型探针误报。race 291 的 results.points=0 有 24 行，转文本等于 '0' 是 0 行。实际偏差是用了赛果积分，参考要求车队积分榜 constructorStandings。",
    "D24-1321": "两轮 SQL 都把库名 Student_Club 当成 event.event_name。仅删掉这个人为增加的条件即可在同一人、同一年范围内恢复参考结果。",
    "D24-1325": "两轮继续把 club events 写成 event.type 的精确值，N2 已显示零命中。题面里的 club events 限定业务范围，未给出同名类别。",
    "D24-1342": "两轮使用活动日期和活动类型查海报，N2 两项皆为零。应从开支描述和开支日期绑定，而非增加活动类别。",
    "D24-0333": "TR008 是分子标识，molecule.label 是致癌性标签。两轮 SQL 都照搬 N1 的 label；换到 atom.molecule_id 后能查到含碳记录。",
    "D24-0981": "这轮补了赛事名称，但仍把车手名两列带进 SELECT。题目通过最年轻车手确定范围，返回字段是赛事年份、名称、日期和时间。",
    "D24-0050": "两轮照搬原 SQL，把普通地址 Street 当邮寄地址 MailStreet，且输出顺序颠倒。随题证据已明确 postal street 与 mailing street 同义。",
    "D24-0030": "本轮把年级比较改成整数，仍额外限定了 Low Grade 和 High Grade，并多输出总人数。直接使用目标 K-12 统计列即可限定人群口径。",
    "D24-0031": "本轮删掉多余的学校名，但保留了 Low Grade='1' AND High Grade='12'。这会改变参与第 10、11 名排序的学校集合。",
    "D24-0270": "本轮从比较两类行数改成 MAX(label)。MAX 只能找到字面顺序最大的类别，无法判断哪一类占多数。",
    "D24-0598": "改写了浮点乘除顺序，仍把整个分母限制在 2010–2011。发布 Gold 用全部 Student 徽章作分母，题干对分母口径较简略，应独立确认。",
    "D24-0892": "本轮从累加单场积分变成取单场最高积分。仍取自 results，参考使用 driverStandings 的积分。",
    "D24-0897": "前轮请求传输失败，本轮成功生成 SQL。按赛果中的胜场和积分计算，与发布 Gold 按排名历史记录统计的口径不同。题意与基准的业务定义需要复核。",
    "D24-0904": "前轮没有 SQL，本轮查了 results.milliseconds。最快圈应绑定 lapTimes.milliseconds，赛果的毫秒字段度量不同。",
    "D24-0949": "删掉了多输出的积分列，但仍按 results 里的各场积分累加。参考是从 constructorStandings 选某个排名记录中的最高积分。",
    "D24-0962": "本轮把分子和分母都改成按车手去重，参考按车手参赛记录计数，并用 results.laps。题干写 drivers，车手与参赛次数的分母口径需核。",
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def structure_notes(notes):
    return "".join(f"<p>{escape(name)}</p><pre>{escape(json.dumps(value, ensure_ascii=False, indent=2))}</pre>"
                   for name, value in notes.items())


def render(rows, totals):
    sections = []
    for row in rows:
        tags = " · ".join(row["labels"]) or "待人工确认"
        detail = row["manual"] or "以下是 SQL 和 AST 差异，具体错因需结合题意与实库验证。"
        source = ""
        for key, label in (("historical", "历史答对 SQL"), ("previous", "上一轮失败 SQL"),
                           ("current", "本轮 SQL"), ("gold", "发布 Gold")):
            source += f"<h4>{label}</h4><pre>{escape(row[key] or '无已通过校验的 SQL')}</pre>"
        sections.append(
            f'<details class="case"><summary><strong>{escape(row["id"])}</strong> {escape(row["db"])} · '
            f'{escape(row["change"])} · {escape(tags)}</summary><p><strong>{escape(row["question"])}</strong></p>'
            f'<p>随题证据 {escape(row["evidence"] or "无")}</p><p>{escape(detail)}</p>'
            f'<p>本轮规则 {escape(", ".join(row["rules"]) or "未触发新增规则")}</p>'
            f'{structure_notes(row["diff"])}{source}</details>'
        )
    headings = (
        f"原 SQL 逐字相同 {totals['SQL 原文未变']} 道 · "
        f"SQL 改写但结果集合相同 {totals['改写后结果集合仍相同']} 道 · "
        f"结果集合改变但仍失分 {totals['结果改变仍失分']} 道 · "
        f"前轮无 SQL、本轮仍未通过 {totals['前轮无可用 SQL']} 道 · "
        f"无通过校验的 SQL {totals['无通过校验的 SQL']} 道"
    )
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Dev 2024 · 81 题改错对照</title>
<style>
body{{max-width:1050px;margin:2rem auto;padding:0 1rem;font:16px/1.65 system-ui,sans-serif;color:#162132;background:#f4f6fa}}
input{{display:block;box-sizing:border-box;width:100%;padding:.65rem;border:1px solid #9aa7ba;border-radius:4px;margin:.7rem 0 1rem;font:inherit}}
.case{{background:#fff;border:1px solid #d0d9e4;border-radius:5px;margin:.6rem 0;padding:.7rem 1rem}}
summary{{cursor:pointer}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;background:#edf1f7;padding:.7rem}}h4{{margin-bottom:.3rem}}
</style><body><h1>Dev 2024 · 81 道仍未恢复题</h1><p>{headings}</p>
<p>范围为最终评分中未标 Gold 待核且未通过的题。AST 标签只用于定位相异之处。原 SQL 未变的题也可能有执行超时。</p>
<label for="search">按题号、库或错误线索筛选</label><input id="search" type="search">
{''.join(sections)}
<script>
const cards = [...document.querySelectorAll('.case')];
document.getElementById('search').addEventListener('input', event => {{
  const query = event.target.value.trim().toLowerCase();
  cards.forEach(card => {{ card.hidden = !card.textContent.toLowerCase().includes(query); }});
}});
</script></body></html>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    trace_path = AUDIT / "bird_dev2024_scoped_memory_115_final.json"
    current = read(trace_path)["cases"]
    ex = read(AUDIT / "bird_dev2024_scoped_memory_115_final_ex.json")
    prior = read(AUDIT / "bird_dev2024_n4_guard_regression_175.json")["cases"]
    if sha256(trace_path) != ex["trace_sha256"] or sha256(args.archive) != read(
        AUDIT / "bird_dev2024_ex_ceiling.json"
    )["sources"]["archive_sha256"]:
        raise ValueError("Trace or historical archive has changed")
    cohort = {case_id for case_id, score in ex["cases"].items() if not score["ex"] and not score["gold_pending_reason"]}
    if len(cohort) != 81:
        raise ValueError("Expected the 81-case cohort")
    archived, questions = archive_records(args.archive), load_questions()
    rows, jobs = [], []
    totals = Counter()
    catalogs = {db: load_catalog(db) for db in {current[case_id]["db_id"] for case_id in cohort}}
    for case_id in sorted(cohort):
        now, before, history, q = current[case_id]["M1"], prior[case_id]["M1"], archived[case_id], questions[case_id]
        db = q["db_id"]
        today, previous = now["N4"].get("sql"), before["N4"].get("sql")
        if today and previous and today != previous:
            jobs.append((case_id, db, q["difficulty"], q["SQL"], {"current": today, "previous": previous}, {}, False))
        labels, diff = set(), {}
        if today:
            try:
                labels, diff = differences(q["SQL"], history["psql"], today, catalogs[db])
            except (ValueError, sqlglot.errors.SqlglotError) as error:
                diff["定位异常"] = str(error)[:200]
        if now["N4"].get("findings"):
            diff["N4 校验记录"] = now["N4"]["findings"]
        if not today:
            diff["N4 拒收的候选与记录"] = now["N4"].get("attempts", [])
        if now["N5"].get("error"):
            diff["N5 执行状态"] = now["N5"]["error"]
        rules = now["N4"]["activated_recovery_rule_ids"]
        totals["规则触发"] += bool(rules)
        rows.append({"id": case_id, "db": db, "question": q["question"], "evidence": q.get("evidence") or "",
                     "labels": sorted(labels), "diff": diff, "manual": NOTES.get(case_id) or MANUAL.get(case_id),
                     "current": today, "previous": previous, "historical": history["psql"], "gold": q["SQL"],
                     "rules": rules})
    pair_results = {}
    with ProcessPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(score_question, job) for job in jobs]
        for future in as_completed(futures):
            case_id, scored = future.result()
            pair_results[case_id] = scored["candidates"]
    for row in rows:
        if not row["current"]:
            state = "无通过校验的 SQL"
        elif row["current"] == row["previous"]:
            state = "SQL 原文未变"
        elif row["id"] not in pair_results:
            state = "前轮无可用 SQL"
        else:
            accepted = pair_results[row["id"]]
            groups = [accepted[key]["result_group"] for key in ("previous", "current")]
            if any(group is None for group in groups):
                state = "两轮结果无法重比"
            else:
                state = "改写后结果集合仍相同" if groups[0] == groups[1] else "结果改变仍失分"
        row["change"] = state
        totals[state] += 1
        totals.update(row["labels"])
        totals["人工复核"] += bool(row["manual"])
    args.output.write_text(render(rows, totals), encoding="utf-8")
    print(json.dumps(totals, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
