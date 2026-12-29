# 离线评测原始结果

本目录包含三组有效运行结果（2026-12-29 复跑，`deepseek-chat`，独立临时库，`errors=0`、`fallbacks=0`）：

| 文件 | 组别 |
|---|---|
| `results_raw.json` | A 裸 DeepSeek（极简提示，无知识库/护栏/推荐） |
| `results_rag.json` | B 当前系统：知识库 + 护栏 + 兜底（关闭需求推荐） |
| `results_full.json` | C 完整系统：+需求推荐 |

汇总指标见上级目录 `metrics.csv`、`category_pass.csv`，报告见 `report.md`。

## 复现

在项目根目录执行：

```powershell
python eval/build_eval_set.py
python eval/run_eval.py --mode raw --workers 2
python eval/run_eval.py --mode rag --workers 2
python eval/run_eval.py --mode full --workers 2
python eval/score_eval.py
```

## 评测有效性保护

- `run_eval.py` 如遇模型降级（`fallback=true`）或执行错误，会把结果写到 `results_<mode>.invalid.json`，不覆盖已有有效结果，并返回非零。
- `score_eval.py` 在三组不齐、或任一组存在降级/错误时拒绝生成报告，避免把“降级后的本地演示回复”当作真实模型跑分。
- 请按 `--workers 2` 左右顺序运行，避免并发超过账号限额；如遇 HTTP 429/402，先检查余额/限额再重跑。
- 本评测是开发期自测（规则断言、单次运行、自建题集），不是独立第三方评测；不要把 C 组 100% 当作真实客服质量 100%。
