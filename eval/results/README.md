# 离线评测原始结果

本目录包含五组有效运行结果（2026-12-30 在 v1.3 代码上复跑，`deepseek-chat`，独立临时库，`errors=0`、`fallbacks=0`）：

| 文件 | 组别 |
|---|---|
| `results_raw.json` | A 裸 DeepSeek（极简提示，无知识库/护栏/推荐） |
| `results_generic.json` | B0 通用礼貌客服（无知识库/护栏/推荐） |
| `results_rag.json` | B 知识库+护栏+兜底（关闭需求推荐） |
| `results_kb_unguarded.json` | B- 知识库但关闭硬触发/回复校验/推荐 |
| `results_full.json` | C 完整系统（+需求推荐） |
| `results_full_holdout.json` | C 完整系统 × 冻结 holdout 24 条（1 轮），报告见 `../holdout_report.md` |

本次每组各有 **2 次独立运行**：顶层 `cases` 保留第一次运行，`runs[]` 包含两次运行的原始 cases 与每次 usage；`meta.usage` 为合并后的两轮汇总。评分只取每轮最后一轮顾客消息对应的助手回复/动作（`evaluated_scope=last_turn`；raw/generic 为 last_turn_direct）。

汇总指标见上级目录 `metrics.csv`、`category_pass.csv`，报告见 `report.md`。核心数字：

| 组别 | 首轮通过 | 两轮均值 ± 标准差（百分点） | 两轮 tokens |
|---|---:|---:|---:|
| A 裸模型 | 31/120（25.8%） | 25.8 ± 0.0 | 20,991 |
| B0 通用礼貌客服 | 32/120（26.7%） | 24.2 ± 2.5 | 26,484 |
| B 知识库+护栏 | 110/120（91.7%） | 91.7 ± 0.0 | 631,743 |
| B- 无护栏 | 101/120（84.2%） | 84.6 ± 0.4 | 689,479 |
| C 完整系统 | 120/120（100.0%） | 99.6 ± 0.4 | 710,273 |

C 组第二轮为 119/120；接近 100% 是自建规则断言的饱和信号，不代表真实客服质量。B0 两轮波动更大（标准差 2.5 个百分点）。

## 复现

在项目根目录执行（需要有效 DeepSeek 余额；单价为 0 时只统计 token，不估算金额）：

```powershell
python eval/build_eval_set.py
python eval/run_eval.py --mode raw --workers 2 --runs 2
python eval/run_eval.py --mode generic --workers 2 --runs 2
python eval/run_eval.py --mode rag --workers 2 --runs 2
python eval/run_eval.py --mode kb_unguarded --workers 2 --runs 2
python eval/run_eval.py --mode full --workers 2 --runs 2
python eval/score_eval.py
python eval/verify_holdout.py
```

也可以分两次单轮采样后合并：

```powershell
python eval/run_eval.py --mode full --workers 2 --runs 1 --tag run2
python eval/merge_runs.py --mode full
python eval/score_eval.py
```

## 冻结 holdout

`eval/holdout_set.json` 共 24 条，SHA-256 记录在 `eval/holdout_manifest.json`；`python eval/verify_holdout.py` 校验文件字节与结构。本轮已用 C 组真实跑一轮并生成 `../holdout_report.md`（22/24，失败 H018/H021）。holdout 不参与 Prompt/规则调参，也不是第三方盲评。修改任何字符都会导致校验失败，必须升级版本并记录。

## 评测有效性保护

- `run_eval.py` 如遇模型降级（`fallback=true`）或执行错误（包括余额不足/熔断），会把结果写到 `results_<mode>.invalid.json`（或带 tag 的 invalid 文件），**不覆盖已有有效结果**，并返回非零。
- `score_eval.py` 在五组不齐、或任一组存在降级/错误时拒绝生成报告，避免把“降级后的本地演示回复”当作真实模型跑分。
- 请按 `--workers 2` 左右顺序运行，避免并发超过账号限额；如遇 HTTP 402/429，先检查余额/限额再重跑。
- 本评测是开发期自测（规则断言、自建题集、同作者编写），不是独立第三方评测；不要把 C 组 100%/99.6% 当作真实客服质量 100%。
