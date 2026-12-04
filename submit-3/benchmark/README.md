# 通用多模型跨方法 Text-to-SQL 对比评测套件

本目录提供一套可自由切换 `base_url`、`api_key` 与 `model` 的统一评测脚本，用于在相同模型和相同 BIRD Dev 2024 题集上公平对比 **Direct Baseline**、**DAIL-SQL（Initial / Final）**、**MAC-SQL** 与 **GrainSQL**，并自动输出统一配对对比表（含精确 McNemar $p$ 值、Token 与延迟统计）。

## 文件说明

- [model_config.local.json](./model_config.local.json)：本地模型配置文件（已列入 `.gitignore`，当前已预填武大 MaaS `https://maas.whu.edu.cn/v1` + `deepseek-v4-flash`）。
- [model_config.example.json](./model_config.example.json)：不含密钥的通用配置模板，用于新增其他模型。
- [llm_provider.py](./llm_provider.py)：通用 OpenAI 兼容 HTTP 客户端与按模型配置隔离的 CRN 精确请求缓存。
- [run_comparison.py](./run_comparison.py)：统一入口脚本（支持断点续跑、全量 1,534 题或分层抽样、任意方法子集组合）。

## 常用命令（请确认后再手动启动）

### 1. 离线配置与依赖自检（0 次 LLM 调用）
```powershell
python D:\Text2SQL\benchmark\run_comparison.py --dry-run
```

### 2. 单条连通性探活（仅发 1 条 `Reply with OK.` 验证 URL / Key / 模型名）
```powershell
python D:\Text2SQL\benchmark\run_comparison.py --probe
```

### 3. 使用本地配置文件跑全部 4 种方法对比（支持断点续跑）
- **先跑 200 题或 500 题分层抽样摸底**：
```powershell
python D:\Text2SQL\benchmark\run_comparison.py `
  --config D:\Text2SQL\benchmark\model_config.local.json `
  --methods direct dail_sql mac_sql grainsql `
  --sample-size 500 `
  --run-name whu-deepseek-v4-flash-dev500 `
  --workers 6
```
- **跑全量 1,534 题（含 GrainSQL 完整三组消融时加 `--grainsql-arms ours_full ours_wo_skill ours_wo_contract`）**：
```powershell
python D:\Text2SQL\benchmark\run_comparison.py `
  --config D:\Text2SQL\benchmark\model_config.local.json `
  --methods all `
  --run-name whu-deepseek-v4-flash-1534 `
  --workers 6
```

### 4. 临时切换其他模型 / URL / API-Key（命令行覆盖，不改配置文件）
```powershell
python D:\Text2SQL\benchmark\run_comparison.py `
  --base-url https://your-endpoint/v1 `
  --api-key sk-xxxx `
  --model qwen2.5-coder-32b-instruct `
  --run-name qwen25-coder-1534 `
  --methods all `
  --workers 6
```

### 5. 仅汇总已有断点结果（0 次 LLM 调用）
```powershell
python D:\Text2SQL\benchmark\run_comparison.py --run-name whu-deepseek-v4-flash-1534 --summarize-only
```

所有运行断点与最终对比报告（`comparison.md` / `comparison.json`）均保存在 `D:\Text2SQL\benchmark\runs\<run_name>\`，不会触碰已有冻结实验目录。
