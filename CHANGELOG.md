# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and this project uses [Semantic Versioning](https://semver.org/).

## [1.1.0] - 2026-12-29

### Added

- **需求识别与推荐**：13 类美业需求 + 通用选项目指引；结构化推荐方案、推荐项目、注意事项与追问；`/api/meta` 与前端推荐卡；本地确定性推荐兜底。
- **抖音私信通道适配**：官方 Webhook 验签/challenge、事件解析与去重、会话映射、`/im/send/msg/` 场景一回复、outbox 与出站清洗；本地模拟器 `/douyin-sim`；文字自动留资/脱敏确认/人工回复回传。
- **离线评测体系**：120 条评测集、A/B/C 三组对比跑分、自动评分、指标/分类 CSV、作品集版报告与 5 个 badcase；原始结果可复现。
- **真人研究套件**：3 位从业者专家评审 + 5–8 位目标消费者可用性测试的协议、刺激材料、空白表、模拟预演与汇总脚本。
- **作品集材料**：案例研究、研发发现台账、演示脚本与截图。
- **工程化**：MIT License、CI workflow、Dockerfile、`.dockerignore`、`.gitattributes`、`scripts/seed_demo.py`、SECURITY/CONTRIBUTING/CHANGELOG、英文概览。
- **质量保护**：`run_eval.py` 在降级/错误时不覆盖有效结果；`score_eval.py` 在三组不全或存在降级时拒绝生成报告。

### Fixed

- “真人”身份询问误触发人工转接（`E091`）。
- 迟到、周末高峰、八折议价等高频问法检索缺口（`E072`/`E074`/`E079`）及折扣护栏回归。
- 推荐场景留资表单出现的误弹问题；纯需求陈述不自动弹大表单。
- 若干文档/接口一致性问题（版本、评测数字、演示数据脚本）。

### Changed

- 版本号升级为 1.1.0；`/api/meta` 增加 `version` 字段。
- 评测有效结果以 2026-12-29 复跑为准：A 26/120（21.7%）、B 110/120（91.7%）、C 120/120（100.0%）；C 组 100% 为自建规则断言饱和，不代表真实客服质量 100%。
- 浏览器 UI 测试默认自动创建独立会话/用户，不再依赖固定演示 ID。

## [1.0.0] - 2026-12-28

### Added

- 初始版本：客户对话页、坐席工作台、数据看板；DeepSeek + 本地知识库/BM25；合规护栏、留资、CSAT、转人工、AI 总开关、知识回流、通知日志、看板统计。
- 40 项单元测试与 Chrome CDP 浏览器端到端走查。

[1.1.0]: https://github.com/xiaoli1007/yueyan-ai-customer-service/releases/tag/v1.1.0
