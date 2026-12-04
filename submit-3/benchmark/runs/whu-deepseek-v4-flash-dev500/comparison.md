# Cross-Model Comparison: `deepseek-flash` (whu-deepseek-v4-flash-dev500)

- Endpoint: `https://api.deepseek.com/chat/completions`
- Common completed cases: **967** (scorable: **965**, unseen: **650**)

## Overall (965 scorable)

| Method | Correct | EX | vs `grainsql_full` (0→1 / 1→0 / Net / Exact p) | Avg Prompt | Avg Comp. | p50 s |
|---|---:|---:|---|---:|---:|---:|
| direct | 624 | 64.66% | 82/47 (+35, p=0.002618) | 587 | 794 | 4.16 |
| dail_initial | 648 | 67.15% | 77/66 (+11, p=0.4031) | 1580 | 613 | — |
| dail_final | 638 | 66.11% | 78/57 (+21, p=0.08481) | 3146 | 1195 | 6.45 |
| mac_sql | 664 | 68.81% | 62/67 (-5, p=0.7249) | 6051 | 4694 | 27.34 |
| grainsql_full | 659 | 68.29% | — | 5108 | 7183 | 37.08 |
