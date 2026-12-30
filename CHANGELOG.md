# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and this project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### 范围边界（未实现，不计入任何已发布版本）

- 抖音 live 真实联调（access_token 刷新、24 小时会话窗口/条数限制实测、公网回调）未完成；v1.3 仍为官方协议适配层 + simulator + mock HTTP。
- 通知通道（企业微信群机器人 / PushPlus / Server酱）未用真实账号联调；代码、重试与送达语义已就绪。
- 实时排班 / 预约锁位 / 改期 / 取消未实现；当前 `knowledge/schedule.md` 为静态知识。
- 微信/美团官方客服接入、账号自助管理/MFA/登录审计、公网多租户计费未实现。

### 12-30 v1.3 复跑与冻结 holdout 实测

- 在 v1.3 代码上复跑五组开发集（各 2 轮，`errors=0/fallbacks=0`）：C 组首轮 120/120、两轮均值 99.6%±0.4。
- 冻结 holdout 24 条用 C 组实测一轮：**22/24（91.7%）**，失败 2 条（H018 八折口径、H021 退卡转人工原因口径），见 `eval/holdout_report.md`；不改 holdout 断言。

## [1.3.0] - 2026-12-29

### Added

- **服务端可吊销会话**：SQLite `sessions` 表 + `jti`；logout 立即失效，修改密码/删除账号会让旧会话自动失效；会话过期清理。
- **PBKDF2 密码哈希**：`ADMIN_PASSWORD_HASH` / `AGENT_PASSWORD_HASH`，`python -m app.auth hash-password` 生成；明文密码默认不参与登录（`ALLOW_PLAINTEXT_PASSWORDS=1` 显式兼容旧配置）。
- **启动安全校验**：`AUTH_ENABLED=1` 时要求 `AUTH_SECRET` ≥32 字符且非占位值、至少一个管理员哈希、拒绝示例/弱口令哈希。
- **公开接口脱敏 + 坐席接口鉴权**：`GET /api/conversations/{id}` 返回消息/meta/线索联系方式全部脱敏；完整线索改走 `GET /api/agent/conversations/{id}`（需 admin/agent）；会话 ID 提升为 128-bit 随机。
- **敏感操作二次确认 + 审计**：`GET /api/data/export` 与 `DELETE /api/conversations/{id}` 需要 `X-Reauth-Password`（管理员密码），并写入 `audit_logs`；`GET /api/audit/logs` 可查。
- **通知默认脱敏**：`NOTIFY_INCLUDE_PII=0` 时外部通知只带掩码联系方式 + 坐席台链接；设为 1 才带完整号码。
- **否定词极性修复**：排除“不仅/不但/不错/不断/不同/无论”等含“不/无”的非否定词；同分句按否定次数奇偶判断，双重否定（如“没有不保证”）按肯定处理。
- **有界内存结构**：限流桶硬上限 + 定期清理；会话锁改为固定 256 段分段锁。
- **冻结 holdout 打分**：新增 `eval/score_holdout.py`（读 `eval/holdout_set.json` 与 holdout 结果文件，输出 holdout_report.md）；`scripts/check_eval_assets.py` 校验 holdout 结果与报告。生成报告需先有 DeepSeek 余额：运行 `python eval/run_eval.py --mode full --dataset holdout_set.json --tag holdout` 后再运行 `python eval/score_holdout.py`。

### Changed

- Prompt 结构优化：稳定指令/红线/门店资料前置，动态时间/状态/检索/推荐后置，利于服务端前缀缓存。
- 报告成本列未配置单价时显示“—（未配置单价）”，不再显示 0.0；B0 表述改为“谨慎型弱基线”并解释总分是合取指标。
- 单元/安全回归测试从 60 项增加到 **70 项**。

### Fixed

- `GET /api/conversations/{id}` 无鉴权返回明文手机号（公开接口现在脱敏，坐席接口才返回完整）。
- 会话无法吊销、明文密码比较、AUTH_SECRET 缺失时静默生成随机值（现在启动即拒绝）。
- “不仅免费送 / 不但可以打折 / 没有不保证”等否定护栏绕过。
- 通知正文把完整联系方式发给第三方 SaaS 与“日志脱敏”矛盾（默认正文也脱敏）。

## [1.2.0] - 2026-12-29

### Added

- **登录与权限**：`app/auth.py` 提供 admin/agent 两种角色、HMAC-SHA256 签名 HttpOnly 会话 Cookie、CSRF Token；新增 `/login`、`/api/auth/me|login|logout`；管理页面与 API 按角色保护；登录/写接口/Webhook 独立滑动窗口限流；`GET /api/health`；Docker `HEALTHCHECK`。
- **隐私运营能力**：管理员 `GET /api/data/export` 数据导出、`DELETE /api/conversations/{id}` 删除会话关联数据；`POST /api/knowledge/reload` 热重载；`GET /api/llm/usage` 展示 token/成本/熔断状态。
- **可靠性**：LLM 超时重试、连续失败熔断、上下文裁剪、usage/成本统计；通知通道退避重试；抖音异步事件重试、challenge TTL 防重放、出站按句边界截断。
- **数据治理**：`conversations.is_demo` 标记演示会话并支持 `include_demo=0` 排除；`version` 列配合每会话 RLock 防止接管竞态；`handoff_event_count` 与 `handoff_count` 分开口径；渠道事件 payload 脱敏与 TTL 清理；SQL 聚合看板。
- **评测升级**：新增通用礼貌客服（`generic`）与“知识库但无护栏”（`kb_unguarded`）基线；内容/安全/动作指标拆分；`--runs N` 重复运行方差；token/成本列；统一“只看最后一轮”口径；冻结 24 条 holdout 及 SHA-256 校验脚本。
- **工程**：`scripts/check_release.py`（必需文件/敏感文件/密钥与本机路径扫描）、`scripts/check_eval_assets.py`；CI 增加发布检查、评测资产冒烟、JS 语法、Docker 构建与容器健康冒烟；新增 19 项安全/可靠性回归测试（总计 60 项）。

### Changed

- `.env.example` 默认 `AUTH_ENABLED=1`，提供示例占位密码/AUTH_SECRET 并在 README/SECURITY 明确要求替换；本地演示可设 0。Dockerfile 不再强制 `DEMO_MODE=1`。
- `LEARNED_PATH` 默认改到 `data/learned_pending.md`；旧 `knowledge/learned_pending.md` 取消跟踪并加入 `.gitignore`。
- 价格白名单只从 `projects.json` 的 `price`/`original_price` 结构化字段生成；知识检索收紧别名反向包含与 `confident` 判定。
- 回复兜底优先级调整：安全兜底不能被推荐模板覆盖；人工顾问历史消息加角色标签并受 token 预算约束；推荐器可用最近一轮用户消息做指代补全。
- 通知 `ok` 只表示外部通道送达；仅写日志为 false，日志副本先做 PII 脱敏。

### Fixed

- E120 抖音文字留资“先兜底再确认”重复回复：识别到本人新联系方式后直接脱敏确认并转人工。
- 自动留资误收“我朋友/同事的手机号”等第三方联系方式。
- CSAT 重复提交返回 409；`submit_lead` 确认消息不再回显完整联系方式；`/api/dashboard/leads` 脱敏。
- 抖音 Webhook 在 simulator 下也强制验签；challenge 在 TTL 内重复成功被拒绝；出站清洗覆盖 vx/V信/加我/二维码/扫码。
- 人工坐席消息不再作为无标签 assistant 历史注入模型；客户端 API 请求加超时、CSRF 头、Cookie 与页面隐藏时暂停轮询。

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
[1.2.0]: https://github.com/xiaoli1007/yueyan-ai-customer-service/releases/tag/v1.2.0
[1.3.0]: https://github.com/xiaoli1007/yueyan-ai-customer-service/releases/tag/v1.3.0
