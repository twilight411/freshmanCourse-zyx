# data/bird-train 来源说明（BIRD 训练集，τ1/τ2 离线库蒸馏原料）

- 来源：BIRD 官方 train  split（论文口径：69 个与评测库不相交的训练数据库、9,428 条 question-SQL 对）。
- 就绪时间：2026-12-01（工作区 `D:\Text2SQL\data\bird-train\`）。
- 用途：仅从训练集蒸馏 196 个 τ1 类型化 CTE 模板与 5,908 个 τ2 匿名骨架（只读、SHA-256 校验的 SQLite 资产），评测库（BIRD Dev 2024 / 2025.11）不参与蒸馏，训练/评测库不相交。

## 本目录收录（轻量元数据，可直接核验）

| 文件 | 大小 | 说明 |
|---|---:|---|
| `train.json` | 4.2 MB | 9,428 条训练问答对（question / SQL / db_id） |
| `train_gold.sql` | 1.7 MB | 训练集金标 SQL |
| `train_tables.json` | 712 KB | 训练库 schema 描述 |

## 未收录（体积原因，仅存于本地工作区）

- `train_databases/`（31 GB）：69 个训练数据库的 SQLite 文件。复核蒸馏产物时可按官方 BIRD train 包重新下载，目录结构与官方发布一致。
