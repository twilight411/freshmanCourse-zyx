# submit-3：第六阶段留出验证 + 统一对比评测 + 论文修订（2026-11-28 ~ 12-04）

> **评审先读 [汇总.md](汇总.md)**：任务说明、逐条验收对照、证据索引、负结果与风险、复盘。全部文件的 SHA-256 与来源路径见 [清单.md](清单.md)。

## 目录导航

| 目录 | 内容 |
|---|---|
| `benchmark/` | 统一多模型对比评测套件（Direct / DAIL-SQL / MAC-SQL / GrainSQL，断点续跑、CRN 缓存、配对 McNemar）+ 4 个隔离消融 pilot 脚本 + deepseek-flash / gpt-6-luna 两批评分证据（`runs/`） |
| `stage6/` | 第六阶段错题卡留出验证：32/33/34 三份报告、冻结样本清单、逐题 EX、查库证据、回放代码、gpt-6-luna 全量冻结归档（zip） |
| `paper/` | 论文 draft-2.1（ACL 8 页投稿稿，`main.pdf` 已编译）、draft-2（中英对照）、draft-1.5（逐句审校文档 `AUDIT_AND_LOGIC_CHAIN.md`）、12-03 打包 zip |
| `data/` | BIRD train 蒸馏原料元数据（train.json / train_gold.sql / train_tables.json）与来源说明；31 GB SQLite 未收录 |

## 脱敏与取舍说明

- **不含** API 密钥与本地模型配置（`model_config.local.json` 等已按 `.gitignore` 排除，仅收 `model_config.example.json`）。
- **不含** 各方法完整原始 LLM 输出（约 119 MB）与 31 GB 训练库 SQLite；收录的评分/轨迹级证据足以复算本文全部数字，原始输出可按 `benchmark/README.md` 断点续跑复现。
- 论文目录剔除了 LaTeX 编译中间文件（`.aux/.log/.out/.blg`），保留全部源码、参考文献与 `main.pdf`。

## 快速核验（无需任何 API Key）

```powershell
# 1. 复算 deepseek-flash 配对对比表（与 comparison.md 对照）
python -c "import json; d=json.load(open('benchmark/runs/whu-deepseek-v4-flash-dev500/comparison.json',encoding='utf-8')); print({k:v['ex'] for k,v in d['overall']['methods'].items()})"

# 2. 抽查任一 pilot 的逐题 EX（例：投影剪枝 328 题）
python -c "import json;rows=[json.loads(l) for l in open('benchmark/runs/whu-deepseek-v4-flash-dev500/pilot_projection_pruning/scores.jsonl',encoding='utf-8') if 'candidates' in l];print(sum(r['candidates']['ours_full']['ex'] for r in rows),'/',len(rows))"

# 3. 核对第六阶段 54 题冻结外验汇总（应为 off=27 / on=27 / gains=0 / losses=0 / changed=2）
python -c "import json;print(json.load(open('stage6/evidence/stage6_luna_frozen_confirmation_ex.json',encoding='utf-8'))['summary'])"

# 4. 校验文件完整性（与 清单.md 中 SHA-256 对照）
certutil -hashfile benchmark/runs/whu-deepseek-v4-flash-dev500/comparison.json SHA256
```
