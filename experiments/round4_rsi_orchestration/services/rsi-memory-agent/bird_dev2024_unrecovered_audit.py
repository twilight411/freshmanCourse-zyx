"""Build the offline SQL and node audit for cases unrecovered by the N4 replay."""

import argparse
from collections import Counter
from html import escape
import json
from pathlib import Path
import re

import sqlglot
from sqlglot import exp

from bird_dev2024_n1_compare import reference
from bird_dev2024_n1_experiment import load_questions
from bird_dev2024_n1_score import load_catalog
from bird_dev2024_workflow_ex import sha256


MANUAL = {
    "D24-0004": "Predicate。Directly Funded 在对应列里零命中，实际值是 Directly funded。只改大小写后返回 623 行，仍漏掉 NULL 电话。再去掉 SQL 自加的 Phone IS NOT NULL，结果集合与参考一致。",
    "D24-0009": "Schema Linking + Predicate。选择 schools.FundingType，原值零命中。参考路径用 frpm.Charter Funding Type。SQLite 实测新版为 0，参考为 2。",
    "D24-0021": "题意待核。Los Angeles 可指城市或县。新版用 City 得 75，参考按 County 得 249。题干没有明确写县。",
    "D24-0030": "Analytical & Structural + Predicate。题目只问城市，SQL 多返总人数；同时给 Low Grade 和 High Grade 新增过滤，而 K–12 度量本身已描述目标年龄段。",
    "D24-0032": "Analytical & Structural + Predicate。题目问比率，SQL 多返学校名，对 K–12 计数又加了 Low Grade/High Grade 条件，还需复核整数除法。",
    "D24-0042": "Schema Linking 待核。SQL 选 SOCType 得 High Schools (Public)，Gold 选 EdOpsName 得 Traditional。两列分别是学校类型与教育选项，题干的 type of education 没指定字段。",
    "D24-0043": "Predicate。找最低成绩时没有处理空分数。SQLite 升序会让 NULL 在非空分数前，最低已知成绩的候选集需要单独限定。",
    "D24-0048": "Predicate。题干要求 merged，N1 和最终查询都漏了 StatusType。只加 StatusType = 'Merged'，实库比率从 2.3946 恢复到 0.5714，结果集合与参考一致。",
    "D24-0082": "Analytical & Structural。随题证据明确按经度绝对值取最大，SQL 按带符号经度排序，实库得到 Adult，参考得 K-8。",
    "D24-0088": "Analytical & Structural。题干先要管理员邮箱，再要学校名。SQL 把两列顺序反了。实库两版都返回相同邮箱和 NULL 学校名，位置交换。",
    "D24-0091": "Analytical & Structural。题目问哪一年更高，SQL 返回两个平均数，未输出比较结论。",
    "D24-0199": "Analytical & Structural。题目数分子，SQL 数原子连接后的行。只改成 COUNT(DISTINCT molecule.molecule_id)，实库由 17 恢复到 11。",
    "D24-0319": "Schema Linking + Analytical & Structural。SQL 数 connected 的行，没有绑定 atom.element 及按元素区分。",
    "D24-0366": "Schema Linking。随题证据将 rule of playing card 明确定义为 format；SQL 去查 rulings.text/date。实库 0 行，参考使用 legalities.format 得 32 行。",
    "D24-0407": "输出口径待核。SQL 返回外语表的 type，官方参考返回 cards.subtypes 和 supertypes。题意里的 types 涉及不同粒度。",
    "D24-0440": "Schema Linking。外文卡名 A Pedra Fellwar 应查 foreign_data.name。SQL 却筛 cards.name，N2 已记录零命中。",
    "D24-0597": "Predicate + 粒度待核。SQL 把精确 India 改成包含匹配，并改为按用户去重。应独立核对题意中的地区与徽章计数口径。",
    "D24-0599": "Analytical & Structural。SQL 把逐条历史类型 ID 用 GROUP_CONCAT 合成一格，输出粒度改变。",
    "D24-0708": "30 秒离线评分超时。SQL 另把评论里的网页地址映射到 users.WebsiteUrl，参考用 comments.text。超时和业务角色偏差分别记录。",
    "D24-0743": "Analytical & Structural。分母只计 JOIN 后的英雄，而且额外四舍五入；题目要相对所有英雄的比例。",
    "D24-0812": "题干与随题证据的输出口径不同。题干写 full names，新版选 full_name，随题证据和 Gold 选择 superhero_name。LIMIT 未指定排序，且 full_name 列可含占位符。",
    "D24-0852": "Predicate。circuits.country 存国家，NOT IN ('Asia','Europe') 无法排除这两个洲。需要从洲到国家的有依据映射。",
    "D24-0882": "Schema Linking。把赛事名绑成 circuits.name。只改为按 races.name = 'Singapore Grand Prix' 筛选并取 MIN(year)，实库恢复到 2008。",
    "D24-0949": "Schema Linking + Analytical & Structural。用 results 里的比赛结果全库累加车队积分，参考走 constructorStandings 取最高积分；输出还多了一列。",
    "D24-0950": "Schema Linking。题目要特定比赛的车队零积分，SQL 用 results 的记录做筛选，参考使用 constructorStandings 的车队积分。",
    "D24-1003": "Predicate。内层在加拿大大奖赛里找到最多事故的车手，外层计数漏了加拿大大奖赛范围。只补回外层赛事条件，实库从 18 恢复到 2。",
    "D24-1005": "时长口径待核。题干没限定单位，SQL 用 milliseconds 的数值最大值，随题证据指定 duration，Gold 对其文本排序。实库分别返回 2011266 和 '59.555'，两者需要统一时长表示后另判。",
    "D24-1007": "时长口径待核。Lewis Hamilton 的停站按毫秒取最大与按 duration 文本排序得到不同记录，随题证据指定 duration。",
    "D24-1013": "Schema Linking。仍把 Austrian Grand Prix 当成赛道名，查 circuits.name 零命中。赛事名称应先在 races.name 验证。",
    "D24-1015": "Schema Linking 待核。奥地利大奖赛名走赛道字段，N2 已记录零命中。应与赛事名称字段区分。",
    "D24-1016": "Schema Linking + Analytical & Structural。用 circuits.name 筛奥地利大奖赛；还把同一比赛和车手的停站记录按最快圈排序后只取一行。",
    "D24-1040": "Analytical & Structural。题目只要球员名，SQL 多投影头球准确率。按原表达式排序、仅删掉输出中的辅助评分列，实库结果集合与参考一致。",
    "D24-1068": "Gold 口径争议。普通 AVG 排除 NULL，给出 68.9452；随题证据和 Gold 用总行数作分母，给出 68.8998。需要确认显式公式优先级。",
    "D24-1075": "Predicate。筛选潜力 61 后找最高平衡分，MAX 子查询却跨所有潜力。只在子查询补 potential = 61，实库结果集合与参考一致。",
    "D24-1078": "Analytical & Structural。应返回更年长的一名球员。SQL 输出两人和生日；只保留名字并加 LIMIT 1，实库恢复 Aaron Lennon。",
    "D24-1134": "Schema Linking。随题文字按属性记录的 id 比较 jumping，SQL 使用 Player.id 后再连历史属性取第一条。实库是 -8 对 1。",
    "D24-1157": "Schema Linking。严重血栓筛选来自 Examination，病名却应按题意核对患者级 Patient.Diagnosis。改用检查记录的 Diagnosis 后，实库的诊断内容发生变化。",
    "D24-1198": "Schema Linking。SQL 按 Examination.Diagnosis 筛 APS，实库得到 2 人。按参考的 Patient.Diagnosis 计数得到 16 人。",
    "D24-1258": "Schema Linking。随题证据指定 Laboratory.RA，SQL 用 Laboratory.RF。两种字段口径实库分别给出 1 和 0。",
    "D24-1321": "Predicate。Student_Club 是库的范围，SQL 把它当成 event.event_name 的精确值。额外筛选返回 0，参考得到 13。",
    "D24-1342": "Schema Linking + Analytical & Structural。Posters 应在开支描述查，日期也应是开支日期。SQL 换成活动类型和活动日期，并把单笔金额改成 SUM。",
    "D24-1406": "输出口径待核。SQL 按 Food 类取最高金额并返回 350，Gold 返回 budget_id。Gold 的 MAX 子查询未限定 Food，随题证据明确需要用 Food 子集。",
    "D24-1442": "题意及粒度待核。题干写 events，SQL 以 distinct event_id 为分母，参考却按 budget_id。是否按活动先汇总预算需独立判定。",
    "D24-1472": "Analytical & Structural。按月消费的单行最低值并不能得到年度消费最低的客户。补按客户聚合后仍需核对日期范围，单改粒度未恢复参考结果。",
    "D24-1475": "Analytical & Structural。SQL 在单月行上筛消费小于 30000 后按客户去重，少了逐客户全年汇总及 HAVING。实库新版数出 1746，年度汇总重算为 1123。",
    "D24-1486": "输出契约歧义。题面问是非及差值，SQL 返回了两列 (1, 23505)，Gold 只返回差值 (23505)。差值本身一致。",
    "D24-1526": "Analytical & Structural + Predicate。yearmonth 按月存，SQL 却把整列直接与 '2012'、'2013' 等值匹配，两项均零命中。需按年筛选后分别汇总；原文与证据日期也有差异。",
}

CLUES = ("Schema Linking", "Analytical & Structural", "Predicate")


def archive_records(path):
    text = path.read_text(encoding="utf-8-sig")
    offset = re.search(r"(?m)^const RECORDS\s*=\s*", text)
    if not offset:
        raise ValueError("Historical archive is missing SQL records")
    records, _ = json.JSONDecoder().raw_decode(text, offset.end())
    return {f"D24-{int(r['id']):04d}": r for r in records["full_sqlite_deepseek"]}


def top_shape(sql):
    ast = sqlglot.parse_one(sql, read="sqlite")
    return {
        "output": [item.unalias().sql(dialect="sqlite") for item in ast.selects],
        "count": None if any(item.unalias().is_star for item in ast.selects) else len(ast.selects),
        "aggregate": sorted({function.key for item in ast.selects for function in item.find_all(exp.AggFunc)}),
        "group": ast.args["group"].sql(dialect="sqlite") if ast.args.get("group") else "",
        "order": ast.args["order"].sql(dialect="sqlite") if ast.args.get("order") else "",
        "distinct": bool(ast.args.get("distinct")),
        "limit": ast.args["limit"].sql(dialect="sqlite") if ast.args.get("limit") else "",
    }


def differences(gold, old, new, catalog):
    ref, prior, current = (reference(sql, catalog)[0] for sql in (gold, old, new))
    gold_shape, old_shape, new_shape = (top_shape(sql) for sql in (gold, old, new))
    labels, blocks = set(), {}
    union_tables = ref["tables"] | prior["tables"]
    shared_tables = ref["tables"] & prior["tables"]
    union_joins = ref["join_edges"] | prior["join_edges"]
    shared_joins = ref["join_edges"] & prior["join_edges"]
    for label, values in {
        "新增表（旧版、Gold 都未用）": current["tables"] - union_tables,
        "缺少旧版与 Gold 共有的表": shared_tables - current["tables"],
        "新增连接键对": current["join_edges"] - union_joins,
        "缺少旧版与 Gold 共有的连接键对": shared_joins - current["join_edges"],
        "新增筛选列": current["filter_columns"] - ref["filter_columns"] - prior["filter_columns"],
        "缺少旧版与 Gold 共有的筛选列":
            (ref["filter_columns"] & prior["filter_columns"]) - current["filter_columns"],
    }.items():
        if values:
            labels.add(CLUES[0])
            blocks[label] = sorted(values)
    for label, values in {
        "新增条件（两份参考 SQL 均未使用等价 AST 项）":
            current["filter_conditions"] - ref["filter_conditions"] - prior["filter_conditions"],
        "缺少两份参考 SQL 共有的条件":
            (ref["filter_conditions"] & prior["filter_conditions"]) - current["filter_conditions"],
    }.items():
        if values:
            labels.add(CLUES[2])
            blocks[label] = sorted(values)
    for field, label in (("count", "输出列数"), ("aggregate", "输出聚合"), ("distinct", "顶层 DISTINCT"),
                         ("limit", "顶层 LIMIT")):
        if gold_shape[field] == old_shape[field] and new_shape[field] != old_shape[field]:
            labels.add(CLUES[1])
            blocks[label] = {"当前": new_shape[field], "旧版": old_shape[field], "Gold": gold_shape[field]}
    for field, label in (("group", "是否有顶层分组"), ("order", "是否有顶层排序")):
        if bool(gold_shape[field]) == bool(old_shape[field]) != bool(new_shape[field]):
            labels.add(CLUES[1])
            blocks[label] = {"当前": new_shape[field], "旧版": old_shape[field], "Gold": gold_shape[field]}
    blocks["顶层 SELECT 表达式"] = {name: shape["output"] for name, shape in (
        ("当前", new_shape), ("旧版", old_shape), ("Gold", gold_shape)
    )}
    return labels, blocks


def audit(ex, trace, archived):
    catalogs, results, totals = {}, [], Counter()
    questions = load_questions()
    for cid, score in ex["cases"].items():
        if score["ex"]:
            continue
        case = trace["cases"][cid]
        chain, previous = case["M1"], archived[cid]
        db = case["db_id"]
        if previous["db"] != db or previous["q"].split() != case["question"].split():
            raise ValueError(f"Archive alignment failed for {cid}")
        sql = chain["N4"].get("sql")
        error = score["candidates"].get("accepted", {}).get("execution_error")
        status = "N4 未收到响应" if not sql else "评分执行超时" if error else "执行结果与参考不同"
        labels, blocks = set(), {}
        if sql:
            if db not in catalogs:
                catalogs[db] = load_catalog(db)
            try:
                labels, blocks = differences(previous["gsql"], previous["psql"], sql, catalogs[db])
            except (ValueError, sqlglot.errors.SqlglotError) as error:
                blocks["无法自动定位"] = str(error)[:200]
        warnings = chain["N4"].get("findings", [])
        zero = [finding["detail"] for finding in warnings if finding["code"] == "ZERO_HIT_LITERAL_REUSED"]
        if zero:
            labels.add(CLUES[2])
            blocks["仍使用的零命中字面值"] = zero
            totals["zero_hit"] += 1
        note = MANUAL.get(cid)
        results.append({"id": cid, "db": db, "question": case["question"], "status": status,
                        "labels": sorted(labels), "detail": blocks, "manual": note,
                        "old": previous["psql"], "new": sql, "gold": previous["gsql"], "warnings": warnings,
                        "question_evidence": questions[cid].get("evidence") or "",
                        "n5_error": chain["N5"].get("error")})
        totals[status] += 1
        totals.update(labels)
        totals["manual"] += bool(note)
        totals["no_clues"] += bool(sql and not labels)
    if len(results) != 115:
        raise ValueError("Unexpected number of remaining cases")
    return results, totals


def pretty(content):
    return escape(json.dumps(content, ensure_ascii=False, indent=2))


def render(rows, counts):
    sections = []
    for row in rows:
        tags = " · ".join(row["labels"]) or ("已人工核对差异" if row["manual"] else "待复核")
        note = row["manual"] or (
            "以下是 AST 差异与节点观测，仍需按题意和实库复核。"
            if row["new"] else "模型请求传输失败，未生成 SQL。"
        )
        sql = "".join(f"<h4>{label}</h4><pre>{escape(row[name] or '无 SQL')}</pre>"
                      for name, label in (("new", "当前 SQL"), ("old", "旧版答对的 SQL"), ("gold", "发布 Gold")))
        stages = f"<p>工作流执行状态 {escape(row['n5_error'])}</p>" if row["n5_error"] else ""
        sections.append(
            f'<details class="case"><summary><strong>{escape(row["id"])}</strong> '
            f'{escape(row["db"])}  ·  {escape(row["status"])}  ·  {escape(tags)}</summary>'
            f'<p class="question">{escape(row["question"])}</p><p>随题证据 {escape(row["question_evidence"] or "无")}</p>'
            f'<p>{escape(note)}</p>{stages}'
            f'<h4>AST 差异</h4><pre>{pretty(row["detail"])}</pre>'
            f'<h4>N4 记录</h4><pre>{pretty(row["warnings"])}</pre>{sql}</details>'
        )
    cards = " · ".join(f"{key} {counts[key]}" for key in ("执行结果与参考不同", "N4 未收到响应", "评分执行超时"))
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Dev 2024 · 115 道未恢复题</title>
<style>
body{{max-width:1100px;margin:2rem auto;padding:0 1.25rem;background:#f5f7fa;color:#172230;font:16px/1.65 system-ui,sans-serif}}
header{{margin-bottom:1.6rem}}h1{{font-size:1.85rem;margin-bottom:.4rem}}small{{color:#49576b}}input{{box-sizing:border-box;width:100%;margin:1rem 0;padding:.7rem;border:1px solid #a3aec0;border-radius:5px;font:inherit}}
.case{{background:white;border:1px solid #ccd5df;border-radius:5px;margin:.7rem 0;padding:.75rem 1rem}}summary{{cursor:pointer}}
.question{{font-weight:650}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;background:#eff3f8;padding:.75rem;border-radius:4px}}
h4{{margin-bottom:.3rem}}p{{margin:.7rem 0}}
</style></head><body><header><h1>Dev 2024 · 115 道未恢复题</h1>
<p>{cards}</p><small>三类标签是可重叠的 AST 定位线索。人工复核说明、工作流状态和 SQL 原文随题保留。Gold 用于离线对照。</small>
<label for="search">按题号、库或错因搜索</label><input id="search" type="search"></header>
{''.join(sections)}
<script>
const cases = [...document.querySelectorAll('.case')];
document.getElementById('search').addEventListener('input', event => {{
  const query = event.target.value.trim().toLowerCase();
  cases.forEach(item => {{ item.hidden = !item.textContent.toLowerCase().includes(query); }});
}});
</script></body></html>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("audit", type=Path)
    args = parser.parse_args()
    folder = Path(__file__).resolve().parents[2] / "audit"
    trace_path = folder / "bird_dev2024_n4_guard_regression_175.json"
    trace = json.loads(trace_path.read_text(encoding="utf-8"))
    ex = json.loads((folder / "bird_dev2024_n4_guard_regression_175_ex.json").read_text(encoding="utf-8"))
    original = json.loads((folder / "bird_dev2024_ex_ceiling.json").read_text(encoding="utf-8"))
    if ex["trace_sha256"] != sha256(trace_path) or original["sources"]["archive_sha256"] != sha256(args.archive):
        raise ValueError("Trace or historical archive does not match its evaluated hash")
    rows, counts = audit(ex, trace, archive_records(args.archive))
    args.audit.write_text(render(rows, counts), encoding="utf-8")
    print(json.dumps(counts, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
