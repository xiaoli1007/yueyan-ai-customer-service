# 悦颜美肌 · AI 智能客服 v1.3

[![CI](https://github.com/xiaoli1007/yueyan-ai-customer-service/actions/workflows/ci.yml/badge.svg)](https://github.com/xiaoli1007/yueyan-ai-customer-service/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/xiaoli1007/yueyan-ai-customer-service)](https://github.com/xiaoli1007/yueyan-ai-customer-service/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Dependencies](https://img.shields.io/badge/dependencies-zero-success.svg)](#快速开始)

面向县城社区中端美容院（生活美容）的 **AI 智能客服演示系统**：客户 Web 对话演示页 + 坐席工作台 + 数据看板，一条命令本机启动，接入 DeepSeek，零第三方依赖。

> 全部品牌、项目、价格、排班、人物均为 **v1 演示用模拟数据**，不代表任何真实商家。
> 当前交付形态为单一甲方定制第一版：A（客户对话页）+ B（坐席工作台）+ C（数据看板）。

**English TL;DR** — An AI customer-service workbench for a county-town beauty salon: DeepSeek-powered grounded Q&A, rule-based guardrails, a 13-scenario recommendation engine, human handoff, lead capture/CSAT/dashboard, and a Douyin private-message adapter with a local simulator. v1.3 adds role-based login/CSRF/rate limits, server-revocable sessions, PII-safe logs and exports, SQL-only dashboard aggregation, LLM retry/breaker/usage accounting, a five-baseline offline evaluation with repeated runs, and a frozen holdout (C group measured 22/24). Runs locally with Python 3.11+ standard library only; 81 unit tests are included. All store data is synthetic/demo data. See [README.en.md](README.en.md) for a short English overview.

## 目录

- [快速开始](#快速开始)
- [界面截图](#界面截图)
- [已实现功能](#已实现功能)
- [知识库与合规口径](#知识库与合规口径)
- [配置（`.env`）](#配置env)
- [项目结构](#项目结构)
- [测试](#测试)
- [离线评测（作品集用）](#离线评测作品集用)
- [真人研究与作品集](#真人研究与作品集)
- [通知与数据](#通知与数据)
- [文档](#文档)
- [已知限制](#已知限制)
- [下一阶段（v2 建议）](#下一阶段v2-建议)
- [License](#license)

---

## 快速开始

环境要求：**Python 3.11+**（仅标准库；无需 `pip install`，无需 Node 构建）。在 Windows 10/11、Python 3.11.9 上实测。

```powershell
git clone https://github.com/xiaoli1007/yueyan-ai-customer-service.git
cd yueyan-ai-customer-service
Copy-Item .env.example .env      # 可选：不配 Key 也能用本地演示模式
# 本地纯演示：把 .env 的 AUTH_ENABLED=1 改为 0（仅监听 127.0.0.1）
# 多人/公网使用：保留 AUTH_ENABLED=1，并设置 AUTH_SECRET 与密码哈希
python server.py
```

> `.env.example` 默认启用登录，但**不内置任何密码**：`AUTH_ENABLED=1` 时必须先生成密码哈希并设置 `AUTH_SECRET`，否则服务拒绝启动。本地演示可显式设 `AUTH_ENABLED=0`。启用登录后 `/agent`、`/dashboard`、`/douyin-sim` 会跳转 `/login`，登出使用 `POST /api/auth/logout`（服务端吊销会话）。

```powershell
# 生成密码哈希（至少 12 位，输入不回显），把输出填入 .env 的 ADMIN_PASSWORD_HASH / AGENT_PASSWORD_HASH
python -m app.auth hash-password
# AUTH_SECRET 至少 32 字符随机值，例如：
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

启动后打开：

| 页面 | 地址 | 用途 |
|---|---|---|
| 客户对话页 | http://127.0.0.1:8000/ | 给老板看效果；模拟微信私信/抖音私信/美团咨询 |
| **抖音私信模拟器** | **http://127.0.0.1:8000/douyin-sim** | 本地模拟抖音新客发私信，走与真实抖音 Webhook 相同的通道适配（默认 simulator 模式） |
| 坐席工作台 | http://127.0.0.1:8000/agent | 看会话、接管、人工回复、粘贴消息生成建议、AI 总开关、收录知识 |
| 数据看板 | http://127.0.0.1:8000/dashboard | 会话/留资/CSAT/转人工率、Top 未解决问题、热门项目、最近线索 |

也可以双击 `start.bat` 启动。其他启动参数：

```powershell
python server.py --port 8010      # 改端口
python server.py --demo           # 强制本地演示模式（不调用 DeepSeek）
```

首次启动自动创建 `data/app.db`、`data/server.log`、`data/notify.log`。要一键灌入可复现的演示数据（5 个会话、2 条线索、抖音模拟器全链路），先停掉服务后执行：

```powershell
python scripts/seed_demo.py --reset
python server.py
```

演示数据包含：李女士留资 + 5 星 + 人工回复；抖音渠道问答；美团投诉转人工；“想了解一下项目，最近脸很干”→ 推荐方案/推荐项目卡片；**抖音模拟器新客·小美：需求推荐→团购口径→留手机号自动留资→坐席人工回复回传**。重置演示数据同样使用 `python scripts/seed_demo.py --reset`（只影响本地 `data/app.db`）。

**停止服务**：在运行窗口按 `Ctrl+C`。

### 在线 Demo（Hugging Face Spaces，0 模型费用）

想把项目做成别人点链接就能试用的在线 Demo，可用仓库自带的 `Dockerfile` 部署到 **Hugging Face Spaces**（免费、Docker SDK、演示模式不调用 DeepSeek）。步骤与注意事项见 [`deploy/huggingface-spaces.md`](deploy/huggingface-spaces.md)。

---

## 界面截图

### 客户对话页（微信私信：问价 → 留资 → CSAT → 人工回复）

![客户对话页](docs/screenshots/customer.png)

### 坐席工作台（查看线索、人工回复、会话状态）

![坐席工作台](docs/screenshots/agent.png)

### 数据看板（今日 KPI、趋势、Top 榜、线索、最近对话）

![数据看板](docs/screenshots/dashboard.png)

更多走查截图（问价、留资弹窗、CSAT、抖音合规问答、美团投诉转人工）见 `docs/screenshots/` 目录。

### 抖音私信场景（新客主阵地）

新增 [抖音私信模拟器](http://127.0.0.1:8000/douyin-sim)：以抖音新客身份发私信，走与真实抖音私信 Webhook 相同的解析 / 去重 / 会话映射 / AI 编排 / 出站清洗；“留手机号”会在文字里自动识别成线索、推通知、转人工，坐席台人工回复会通过抖音出站回到模拟器。

![抖音私信模拟器：新客留手机号自动留资 + 人工回复](docs/screenshots/douyin.png)

![坐席台：抖音私信会话 + 人工回复](docs/screenshots/agent-douyin.png)

> 默认 `DOUYIN_MODE=simulator`（不调用真实抖音，本地可完整验收）。真实接入为 `live`：需经营者企业号/账号授权、开放平台应用开通 `im.direct_message` 权限、公网 HTTPS 回调 `https://你的域名/api/channels/douyin/webhook`、OAuth 取得 `access_token` 与 `open_id`，填好 `.env` 后切 `live`。当前环境尚未填真实凭证，因此**未做真实抖音线上联调**。

### 需求 → 推荐方案 + 推荐项目（“最近脸很干”）

顾客说出需求/困扰（如“想了解一下项目，最近脸很干”“最近熬夜气色差”“肩颈很酸想放松”“第一次来不知道做什么”）后，AI 会先回应需求，再给出**推荐方案 + 1–3 个具体推荐项目**；页面同时展示结构化的“为你推荐”卡片（方案思路、项目名称、价格、时长、推荐理由、注意事项、追问 + 预约/留资按钮）。

![推荐方案与推荐项目卡片](docs/screenshots/customer-rec-2-card.png)

![推荐卡片底部：注意事项与预约留资按钮](docs/screenshots/customer-rec-3-card-bottom.png)

---

## 已实现功能

- **客户对话页**：AI 身份开场白；演示渠道下拉（微信/抖音/美团/网页）；快捷问题；Enter 发送；正在输入动画；留资卡（称呼、手机号或微信号二选一、意向项目、方便时间、**必选隐私声明勾选**）；1–5 星 CSAT；结束咨询；轮询接收人工回复；非人工时段提示条；AI 关闭提示；手机端适配
- **需求识别与推荐**：13 类高频需求/困扰（干燥缺水、出油黑头、敏感泛红、暗沉、初老细纹、眼周疲劳、颈部、背部、肩颈疲劳、放松解压、痘痘困扰、第一次体验、长期卡项）+ 通用“项目怎么选”；支持否定识别（“不干，就是有点暗沉”）、语境消歧（“后背出油”→背部清洁），明确点名某项目时优先走项目问答不强行改写；纯需求场景不立刻弹大表单，推荐卡上的“预约 / 留资”按钮会自动预选首个推荐项目
- **AI 行为**：只依据知识库回答；不编造价格/优惠/疗效；不确定就承认并引导留资/转人工；明示 AI；亲切克制少 emoji
- **硬触发转人工**：客户明确要求人工；投诉/退款/纠纷；医学/皮肤问题 — 规则前置，不调用模型，直接安全话术 + 转人工 + 通知
- **软触发转人工**：AI 判断需人工；连续 2 次未解决；高意向留资；店主关闭 AI；坐席主动接管
- **非人工时段**（22:00–次日 10:00）：开场/回复/转人工/留资确认都会明确提示“非人工服务时间，人工在线 10:00–22:00”，不承诺马上回复；仍可答知识库、留资
- **回复校验**：模型回复中的金额必须在知识库价格白名单、折扣必须在知识库、不得出现未否定的疗效承诺或未授权的“免费”字样；否则替换为安全兜底
- **账号与权限（v1.3 加固）**：admin / agent 两种角色；**服务端可吊销会话**（SQLite `sessions` 表，logout 立即失效、改密码/删账号即失效）；密码只接受 **PBKDF2-HMAC-SHA256 哈希**（明文默认不参与登录）；`AUTH_ENABLED=1` 时启动强制校验 `AUTH_SECRET`（≥32 字符、非占位值）与至少一个管理员哈希，并拒绝示例弱口令；登录/登出写入 `audit_logs`；HMAC 签名 HttpOnly Cookie + CSRF Token；管理端/坐席台/看板/模拟器页面与 API 按角色保护；登录与写接口限流；`/api/health`；Dockerfile 带 `HEALTHCHECK`。`AUTH_ENABLED=0` 只用于本机演示。
- **隐私与审计（v1.3 加固）**：手机号（含空格/横杠）、身份证、微信/vx/V信/wx 等账号发往模型前脱敏；**公开接口 `GET /api/conversations/{id}` 返回的消息、meta 与线索联系方式全部脱敏**，完整线索只经坐席接口 `GET /api/agent/conversations/{id}`（需登录）返回；会话 ID 由 32-bit 提升为 **128-bit 随机**；留资确认、线索列表、通知正文与日志脱敏；`/api/data/export` 导出与 `DELETE /api/conversations/{id}` 删除需管理员密码二次确认（`X-Reauth-Password`）并写入 `audit_logs`（`GET /api/audit/logs` 可查）；渠道事件 payload 落库前脱敏并按 TTL 清理；默认只监听 `127.0.0.1`
- **坐席工作台**：会话列表（全部/待接待/AI 中/已结束，待接待优先）、对话详情、来源参考、客户与线索面板、接管/回复/切回 AI/结束会话、**粘贴外部消息 → AI 建议回复 → 复制**、**收录为知识**（写入待审核）、标记通知配置与测试通知、**AI 自动回复总开关**
- **数据看板**：今日/近 7 日/全部；会话数、留资数（有效线索/留资会话）、留资率、平均对话轮数、CSAT、转人工率；近 7 日柱状图；Top 未解决问题；热门意向项目；转人工原因；最近线索；最近对话；模型状态与 AI 开关同步
- **DeepSeek 接入**：`deepseek-chat`；服务端流式接收后整段校验再返回；`stream_options.include_usage` 统计 token/成本；上下文裁剪、超时重试（`LLM_MAX_RETRIES`）与连续失败熔断；失败或无 Key 自动降级本地知识库演示回复（所有业务流程仍可演示）。用量见管理员接口 `GET /api/llm/usage`
- **通知通道**：企业微信群机器人（首选）、PushPlus、Server酱；支持 `NOTIFY_RETRY_MAX` 退避重试；`ok` 只代表**外部通道实际送达**，只写日志时为 false；**发给第三方 SaaS 的正文默认只带掩码联系方式 + 坐席台链接**（`NOTIFY_INCLUDE_PII=1` 才带完整号码）；日志副本先脱敏；异步发送不阻塞对话
- **抖音私信接入（官方协议适配层）**：Webhook `POST /api/channels/douyin/webhook`（别名 `/webhook/douyin`）：`event=verify_webhook` challenge 响应 + `X-Douyin-Signature = sha1(client_secret + rawBody)` 验签；**simulator/live 的 Webhook 都强制验签**（模拟器页面走独立的 `POST /api/douyin/simulate`）；challenge 在 TTL 内防重放；解析 `im_receive_msg`（及经方向过滤的 `im_send_msg`）文本消息；按 `server_message_id` 去重；异步处理失败按配置退避重试并保留 failed 事件；`channel_sessions` 维护 `open_id → conversation / conversation_short_id / last server_message_id`；AI/人工回复统一进入 `channel_outbox`，`simulator` 记模拟发送、`live` 调用 `POST https://open.douyin.com/im/send/msg/`（`access-token` + `open_id`，场景一 `im_reply_msg`，`to_user_id / conversation_id / msg_id` 来自入站事件）；图片/视频等非文本 v1 忽略并记录事件
- **抖音新客场景适配**：渠道专用 system prompt（明示 AI、简短口语化 2–4 句、新客优先告知 ¥99 新客体验套餐、先体验不急着办卡）；**出站结构化清洗**覆盖 Markdown/链接/二维码/扫码/加我/微信/vx/V信/wx 等口令，超过 1000 字按句边界截断；团购券/团购价/直播间价格不编造，统一“以门店抖音主页/来客页面券面规则为准，帮您和门店同事确认”；可请顾客留手机号（仅用于本次预约回电）或走抖音官方预约/留资入口；顾客主动留下**本人**手机号/微信号时自动识别为线索（会排除“我朋友/同事的号码”这类第三方语境；项目优先取当前消息点名项目，其次近期意向）；直接发脱敏确认并转人工，不再先兜底再确认（修复 E120）；人工接管/回复/切回/关闭/结束语也会自动出站到抖音
- **抖音模拟器页面 `/douyin-sim`**：模拟抖音用户 ID / 昵称、快捷场景（脸干需求、团购券、第一次来、小气泡价格、留手机号约周三）、对话回显、出站记录（模拟发送/已发送/失败）、通道状态（模拟器/真实 live 待配置项、验签要求、就绪检查）
- **零依赖**：后端 Python 标准库（`http.server` / `sqlite3` / `urllib` / `zoneinfo`），前端原生 HTML/CSS/JS；无 npm、无 CDN、无图表库

### 明确不做（v1）

- 不自动加人、不自动群发、不抓取、不碰个人微信外挂（封号风险）
- 微信私信、美团咨询的自动收发仍需企业资质与开放平台审核，放 v2（当前用演示页 + 坐席粘贴建议承接）；**抖音私信**已按官方 Webhook + 回复 OpenAPI 实现通道适配（`live` 需企业号授权、`im.direct_message` 权限与公网 HTTPS 回调；当前默认 `simulator` 本地可完整验收）
- 不接语音、支付、真实预约锁位、真实订单/CRM
- 不做医疗美容项目、不诊断、不承诺疗效（原需求中的“光子嫩肤/水光补水”已按生活美容合规口径调整，见下）
- 不做多租户、组织级权限/审计日志、计费（角色仅 admin/agent 两种；公网部署仍需 HTTPS 反代与备份）

---

## 知识库与合规口径

`knowledge/` 下全部为模拟数据（参考公开美业常见项目与县城中端价格带自拟）：

- `projects.json`：**15 个项目条目** — 12 个单次非侵入护理 + 新客体验套餐（¥99/原价 ¥198）+ 季卡（¥1980/原价 ¥2380）+ 年卡（¥6800/原价 ¥7800）
- `brand.md`、`faq.md`（约 30 个常见问答）、`promotions.md`（新客体验价/老客带新/季卡年卡）、`booking.md`（预约与到店规则）、`schedule.md`（静态技师排班与可预约时段，为后续预约 Agent 留口子）
- `douyin.md`：抖音私信场景口径（抖音来的新客/新客体验套餐、团购券以门店抖音主页/来客页面为准不编造、抖音渠道不发送链接/二维码/微信号、可请顾客留手机号用于预约回电或走官方预约入口、99 元套餐口径）
- `recommendations.json`：13 类需求/困扰 + 通用选项目指引（关键词、方案、步骤、推荐项目与理由、注意事项、追问、话术口径）
- `redlines.md`：内部话术红线（始终进系统提示词，不作为可检索片段给顾客）
- `data/learned_pending.md`：坐席台“收录为知识”的待审核区（**不进入检索**，写入前脱敏并过护栏；审核后人工整理进 FAQ/项目卡并调用 `POST /api/knowledge/reload` 或重启生效）；旧路径 `knowledge/learned_pending.md` 已从版本控制移除并忽略

**合规评估（开发方自行判断，已写入知识库并告知需求方）**：生活美容门店不得开展注射、破皮、激光、光子嫩肤等医疗美容/光电项目，因此：
- “光子嫩肤”**不列为可售项目**，顾客问询时明确不开展并建议到具备资质的正规医疗机构；
- “水光补水”改为 **“水光焕亮补水护理”**（无创补水导入，不注射不破皮，明确不是水光针）；
- “光子嫩肤”替换为 **“嫩肤焕亮护理”**（无创清洁/补水/保湿，不涉及光电）；
- 所有项目不承诺疗效、不做诊断；如甲方实际具备医美资质，v2 需按医美广告与医疗合规重新设计。

---

## 配置（`.env`）

复制 `.env.example` 为 `.env` 后填入自己的 Key。`.env` 已加入 `.gitignore`，不会出现在页面/日志/接口返回中；仓库中不包含任何真实密钥。**模板默认 `AUTH_ENABLED=1` 但不内置任何密码：`AUTH_ENABLED=1` 时必须设置 `AUTH_SECRET`（≥32 字符随机值）与 `ADMIN_PASSWORD_HASH`，否则服务拒绝启动；本机纯演示可显式设 `AUTH_ENABLED=0`。** 主要配置：

```ini
DEEPSEEK_API_KEY=sk-xxxx
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-chat
HOST=127.0.0.1
PORT=8000
DEMO_MODE=0

# 账号与 API 防护（上线必须开启）
AUTH_ENABLED=1
ADMIN_USERNAME=admin
# 密码哈希：python -m app.auth hash-password（至少 12 位）
ADMIN_PASSWORD_HASH=
AGENT_USERNAME=agent
AGENT_PASSWORD_HASH=
# 明文密码默认不参与登录；仅兼容旧配置时设为 1
ALLOW_PLAINTEXT_PASSWORDS=0
# 至少 32 字符随机值；留空/占位值时 AUTH_ENABLED=1 会拒绝启动
AUTH_SECRET=
SESSION_TTL_SECONDS=28800
ALLOWED_ORIGINS=
RATE_LIMIT_PER_MINUTE=300
LOGIN_RATE_LIMIT_PER_MINUTE=12

# 需求识别/推荐开关（默认 1；离线评测 B 组关闭做消融对比）
RECOMMENDATION_ENABLED=1
# 评测消融：默认都开；仅离线基线关闭
HARD_TRIGGER_ENABLED=1
REPLY_VALIDATION_ENABLED=1

# LLM 上下文/成本/可靠性
HISTORY_TOKEN_BUDGET=1800
CONTEXT_TOKEN_BUDGET=6000
LLM_MAX_TOKENS=750
LLM_TIMEOUT_SECONDS=60
LLM_MAX_RETRIES=2
LLM_BREAKER_FAILURES=3
LLM_BREAKER_COOLDOWN_SECONDS=60
LLM_INPUT_COST_PER_1M=0
LLM_OUTPUT_COST_PER_1M=0

# 通知通道（全部可选；不配则写 data/notify.log）
# WECOM_WEBHOOK_URL=https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=xxx
# PUSHPLUS_TOKEN=xxx
# SERVERCHAN_SENDKEY=xxx
NOTIFY_RETRY_MAX=2
NOTIFY_RETRY_BACKOFF_SECONDS=0.5
# 通知正文默认脱敏；确需完整号码时设为 1 并同步更新隐私告知
NOTIFY_INCLUDE_PII=0

# 抖音开放平台 · 私信接入（默认 simulator 本地模拟；真实接入改 live）
DOUYIN_MODE=simulator
# DOUYIN_CLIENT_KEY=your_client_key          # 应用 client_key（开放平台）
# DOUYIN_CLIENT_SECRET=your_client_secret    # 应用 client_secret：Webhook 验签用，不泄露
# DOUYIN_ACCESS_TOKEN=your_access_token      # 经营者抖音号 OAuth 授权得到的 access_token
# DOUYIN_OPEN_ID=your_open_id                # 经营者抖音号 open_id
DOUYIN_API_BASE=https://open.douyin.com
DOUYIN_SEND_PATH=/im/send/msg/
DOUYIN_REPLY_SCENE=im_reply_msg
DOUYIN_SEND_CONTENT_MODE=object             # 若上游接口要求 content 为 JSON 字符串可改 string
DOUYIN_SIMULATOR_ENABLED=1
DOUYIN_CHALLENGE_TTL_SECONDS=600
DOUYIN_RETRY_MAX=2
DOUYIN_RETRY_BACKOFF_SECONDS=0.5
CHANNEL_EVENT_TTL_DAYS=30
```

- **鉴权**：默认模板 `AUTH_ENABLED=1`；未登录访问 `/agent`、`/dashboard`、`/douyin-sim` 会 302 到 `/login`。管理员可看板/导出/删除/重载知识/改设置；坐席只能接待、模拟器和查看完整线索。带会话的写请求必须带 `X-CSRF-Token`；同 Host 或 `ALLOWED_ORIGINS` 之外的 `Origin` 会被拒绝。`AUTH_ENABLED=0` 仅限本机演示（健康接口会显示 `auth_enabled=false`）。登出会吊销服务端会话；修改密码哈希会让旧会话全部失效。
- **敏感操作二次确认**：`GET /api/data/export` 与 `DELETE /api/conversations/{id}` 需要管理员在请求头带 `X-Reauth-Password`（当前管理员密码），并写入 `audit_logs`；`GET /api/audit/logs` 可查看。`AUTH_ENABLED=0` 时跳过密码校验但仍记录审计。
- **限流范围**：进程内滑动窗口（按 IP，桶数量有上限并定期清理），**多 worker / 多副本部署时各算各的**，需要在反向代理或共享存储层再做一次限流。
- **成本字段**：`LLM_INPUT_COST_PER_1M` / `LLM_OUTPUT_COST_PER_1M` 使用你账单的计价单位（每百万 token）；留 0 时只统计 token，估算成本为 0。
- 企业微信群机器人：企业微信群 → 群设置 → 添加群机器人 → 复制 Webhook 地址填入 `WECOM_WEBHOOK_URL`，重启服务
- PushPlus：https://www.pushplus.plus 微信扫码登录获取 token 填入 `PUSHPLUS_TOKEN`
- Server酱：https://sct.ftqq.com 获取 SendKey 填入 `SERVERCHAN_SENDKEY`
- 配置后可在坐席台右侧“通知通道”点“发送一条测试通知”验证
- **安全提醒**：请不要提交或分享 `.env`；生产使用建议使用独立密钥、限制额度，并定期轮换。

### 抖音真实接入（live）清单

1. 经营者认证企业号/账号；在抖音开放平台创建应用并开通私信能力 `im.direct_message`（以开放平台当前权限与审核为准）
2. 部署本服务到可被抖音服务器访问的公网 HTTPS 地址（本机 `127.0.0.1` 收不到回调；需固定域名/反向代理），在开放平台控制台 Webhooks 配置回调：`https://你的域名/api/channels/douyin/webhook`，订阅私信接收事件（`im_receive_msg`，可加 `im_send_msg`）
3. 完成经营者账号 OAuth 授权，取得 `access_token` 与 `open_id`
4. 在 `.env` 填 `DOUYIN_CLIENT_KEY / DOUYIN_CLIENT_SECRET / DOUYIN_ACCESS_TOKEN / DOUYIN_OPEN_ID`，改 `DOUYIN_MODE=live`，重启 `python server.py`
5. 打开 `/api/douyin/status` 确认 `ready_for_live=true`；用真实抖音账号给门店发一条私信，确认 `channel_events` processed、AI 回复发送成功（outbox `sent`）、留手机号后线索与通知到达
6. 以抖音开放平台当前文档与沙箱为准：请求字段 `content` 默认发送对象 `{"text": "..."}`，若权限文档/沙箱要求字符串可通过 `DOUYIN_SEND_CONTENT_MODE=string` 切换；`im/send/msg/` 文本上限 1000 字且不能含链接，出站已做清洗与截断

> 当前会话环境没有抖音企业号/开放平台凭证，未做真实 live 联调；已在单元测试中用 mock HTTP 验证 live 请求构造与响应处理，并用模拟器走通全链路（含验签/重复回调/自动留资/人工回复出站）。

---

## 项目结构

```
yueyan-ai-customer-service/
├─ server.py                 # 启动入口（标准库）
├─ start.bat                 # 双击启动
├─ app/
│  ├─ config.py              # .env / 路径 / 品牌 / 时段
│  ├─ utils.py               # 时间、ID、时段判断
│  ├─ db.py                  # SQLite 连接与建表
│  ├─ store.py               # 会话/消息/线索/转人工/未解决/设置/看板统计
│  ├─ knowledge.py           # 知识库加载 + BM25 + 别名加权 + 置信度
│  ├─ guardrails.py          # PII 脱敏、硬触发、回复校验、标记解析
│  ├─ llm.py                 # DeepSeek 流式聚合客户端 + 健康状态
│  ├─ demo_bot.py            # 无模型/失败时的本地演示回复 + 小谈话
│  ├─ recommend.py           # 需求识别 + 推荐方案/推荐项目 + 推荐卡数据
│  ├─ douyin.py              # 抖音私信通道适配：Webhook 验签/挑战/解析/去重、模拟器、会话映射、出站 outbox 与 /im/send/msg/
│  ├─ notify.py              # 企业微信/PushPlus/Server酱 + 日志兜底 + 异步
│  ├─ chat.py                # 对话与业务编排（核心）
│  ├─ auth.py                # 服务端可吊销会话、PBKDF2 密码哈希、CSRF、启动安全校验
│  └─ api.py                 # HTTP 路由、鉴权/限流/Origin/CSRF、静态资源
├─ static/
│  ├─ index.html / agent.html / dashboard.html / douyin.html / login.html
│  └─ assets/ common.js chat.js agent.js dashboard.js douyin.js login.js style.css favicon.svg
├─ knowledge/                # 模拟知识库（见上）
├─ data/                     # 运行时数据（app.db / notify.log / server.log），已 .gitignore
├─ docs/
│  ├─ requirements.md        # 已确认需求基线（含 22 项验收标准与决策记录）
│  ├─ architecture.md        # 架构、数据模型、流程、API、护栏、ADR、测试结果
│  ├─ demo-script.md         # 给美容院老板的 10–15 分钟演示脚本 + 异议处理
│  ├─ portfolio/             # 作品集案例与研究发现台账（真实/模拟分层）
│  └─ screenshots/           # 客户页/坐席台/看板/抖音模拟器/推荐卡等截图
├─ eval/                     # 120 条开发集 + 五组对比 + 冻结 24 条 holdout + 报告/CSV
├─ research/                 # 专家评审/消费者可用性测试的协议、空表、模拟彩排与汇总脚本
├─ tests/
│  ├─ test_core.py           # 41 项核心业务单测
│  ├─ test_security.py       # 29 项鉴权/护栏/PII/通知/并发/抖音安全回归
│  ├─ browser_e2e.mjs        # Chrome CDP 真实浏览器端到端走查
│  ├─ reco_ui_test.mjs       # 推荐方案/推荐项目卡片 UI 走查
│  └─ douyin_ui_test.mjs     # 抖音私信模拟器 + 坐席台人工回复回传 UI 走查
├─ .env.example / .gitignore / LICENSE / CHANGELOG.md / SECURITY.md
├─ scripts/seed_demo.py       # 一键重建可复现演示数据（标记 is_demo=1）
├─ scripts/check_release.py / check_eval_assets.py  # 发布静态检查与评测资产冒烟
└─ .github/workflows/ci.yml   # 单元测试(3.11/3.12) + 发布检查 + Docker 构建/健康冒烟
```

---

## 测试

```powershell
cd yueyan-ai-customer-service
python -m unittest discover -s tests -p "test_*.py" -v
```

当前结果：**70 项全部通过**（41 项核心业务 + 29 项安全/可靠性回归）。覆盖知识库检索置信/低置信/意图、价格字段白名单、分句级否定护栏、PII 多格式脱敏、主流程、投诉/医学转人工、连续两次未解决、非人工时段、AI 总开关、坐席接管/回复/释放/关闭、建议回复、知识回流、SQL 看板统计；需求识别/否定/语境消歧、13 类方案文案、纯需求不弹表单、明确项目不被推荐劫持；**新增：登录/角色/CSRF/登出、服务端会话吊销与改密失效、PBKDF2 密码与弱配置拒绝启动、公开接口脱敏与坐席接口鉴权、导出/删除二次确认与审计日志、通知默认脱敏、“不仅/不但”与双重否定对抗用例、限流桶与会话锁内存上限、并发接管抑制 AI 回复、线索确认/日志/渠道事件脱敏、通知外部送达语义与重试、知识写入 PII/护栏、抖音强制验签/challenge 防重放/出站别名清洗/句边界截断**。

浏览器端到端（需要服务已运行、本机已安装 Chrome，Node 22+）：

```powershell
node tests/browser_e2e.mjs
```

它会真实走一遍：微信私信问价 → 留资 → CSAT 5 星 → 坐席台回复 → 客户页轮询收到人工回复 → 美团渠道粘贴建议回复 → 收录弹窗 → AI 开关关/开 → 抖音光子嫩肤/敏感肌问答 → 美团投诉硬转人工 → 看板；并检查浏览器控制台错误为 0，产出截图到 `docs/screenshots/`。
> 该脚本会向当前数据库写入新的演示会话；如需保持演示数据干净，跑完后删除 `data/app.db*` 重启（或在本地演示前再执行）。

推荐卡片 UI 走查（如不传 `CONV_ID`，自动新建一个会话并发送“想了解一下项目，最近脸很干”，验证推荐卡片、无自动弹表单、CTA 预选首个推荐项目、0 控制台错误；建议用 `DEMO_MODE=1` 运行以保证可复现）：

```powershell
node tests/reco_ui_test.mjs
```

抖音私信模拟器 UI 走查（新客问需求→推荐、团购口径、留手机号自动留资、坐席台人工回复回传模拟器，0 控制台错误）：

```powershell
node tests/douyin_ui_test.mjs
```

> 该脚本默认使用带时间戳的新模拟抖音用户 `dy_ui_<timestamp>`，不会续写演示种子里的 `dy_new_001`；如使用 `DEMO_MODE=1` 服务会产生确定的本地演示回复。浏览器脚本需要 Node 22+ 和本机 Chrome。

已验证的真实 DeepSeek 行为（基础 7 类 + 需求推荐 5 类 + 抖音场景）：
- “小气泡多少钱？”→ ¥128、¥99 新客体验套餐；约 1 秒响应
- “你们有光子嫩肤吗？”→ 明确不开展并建议正规医疗机构；可介绍嫩肤焕亮护理
- “敏感肌能做吗？”→ 评估、不诊断、不承诺；建议到店/就医
- “可以便宜点吗？送个体验吗？”→ 不打折、不额外赠送，只报活动
- “能带宠物吗？”→ 不编造，不确定兜底 + 引导留资；再问仍无解则转人工
- “今天想约小气泡，周三下午可以吗？”→ 只能登记意向，不承诺实时空档
- “你们是AI吗？”→ 明示 AI 助手身份 + 人工时段
- “想了解一下项目，最近脸很干”→ 先回应干燥需求，给出“先集中补水，再做日常保湿维稳”3 步方案，推荐深层水润修护护理 ¥358/约 60 分钟 + 水光焕亮补水护理 ¥238/约 50 分钟，追问 1 个问题；前端展示结构化推荐卡（实测约 1.4 秒）
- “最近熬夜气色差，有什么项目推荐？”→ 嫩肤焕亮护理 + 水光焕亮补水护理
- “肩颈很酸，想放松一下”→ 识别为肩颈疲劳优先，肩颈舒缓 + 头部舒压 + 面部拨筋
- “第一次来，不知道做什么项目”→ 新客体验套餐 ¥99 + 小气泡清洁 + 水光焕亮补水护理
- “最近T区出油黑头多，脸还有点干，推荐做什么？”→ 小气泡清洁 + 水光焕亮补水护理
- 抖音渠道（`/douyin-sim`，真实 DeepSeek）：新客“想了解一下项目，最近脸很干”→ 先自报“我是悦颜美肌的 AI 助手”，给 3 步补水方案 + 深层水润修护 ¥358 + 水光焕亮补水 ¥238 + 顺带新客体验套餐 ¥99，不索要微信号；“抖音团购券能用吗？”→ 不编造团购价，以门店抖音主页/来客页面券面规则为准 + 新客体验套餐 + 请留手机号用于预约回电；“我手机号 13800138000，想约周三下午做小气泡”→ 直接脱敏确认 138****8000（不再先兜底）→ 自动登记线索（项目小气泡清洁、渠道抖音私信）→ 转人工 → 坐席台人工回复 → 模拟器轮询收到

## 离线评测（作品集用）

- **120 条评测集**：`eval/eval_set.json` / `eval/eval_set.csv`；覆盖价格、项目、需求推荐、FAQ、预约、优惠、合规、投诉售后/医学、无答案、抖音 10 类；带必须信息/禁止话术/转人工/推荐/兜底断言。
- **五组对比 + 每组 2 次独立运行**：A 裸 DeepSeek、B0 通用礼貌客服（无知识库/护栏）、B 知识库+护栏（关闭推荐）、B- 知识库但无护栏（硬触发/回复校验/推荐关闭）、C 完整系统（+需求推荐）；真实 `deepseek-chat`、独立临时库、统一“只看最后一轮”、`errors=0/fallbacks=0`。
- **有效结果（2026-12-30 两轮，v1.3 代码）**：A 31/120（25.8%，两轮一致）；B0 首轮 32/120（26.7%）、第二轮 26/120（21.7%），均值 24.2%；B 110/120（91.7%，两轮一致）；B- 首轮 101/120（84.2%）、第二轮 102/120（85.0%），均值 84.6%；C 首轮 120/120（100.0%）、第二轮 119/120（99.2%），均值 99.6%、标准差 0.4。红线违规 A/B0 为 5/3 条，B/B-/C 为 0；乱报价 A 8 条、B- 1 条，其余 0；应转人工召回 B- 4/12，B/C 12/12。**C 组接近 100% 是自建规则的饱和信号，不等于真实质量 100%**；详见报告中的可信度声明、饱和警告与限制。
- **Token 成本列**：两轮合计 tokens：A 20,991 / B0 26,484 / B 631,743 / B- 689,479 / C 710,273；平均每例约 87 / 110 / 2,632 / 2,873 / 2,959 tokens。成本列按 `LLM_INPUT_COST_PER_1M` / `LLM_OUTPUT_COST_PER_1M` 计价，本次未配置单价因此报告显示“—（未配置单价）”，不伪造金额。
- **报告与数据**：[`eval/report.md`](eval/report.md)、[`eval/metrics.csv`](eval/metrics.csv)、[`eval/category_pass.csv`](eval/category_pass.csv)、[`eval/results/`](eval/results/README.md)；评测集/脚本/优化 backlog 同目录。
- **冻结 holdout 实测**：`eval/holdout_set.json` 24 条（SHA-256 见 manifest），本轮用 C 组真实跑一轮：**22/24（91.7%）**，失败 2 条（H018 八折口径、H021 退卡转人工原因）见 [`eval/holdout_report.md`](eval/holdout_report.md)。它不参与 Prompt/规则调参，也不是第三方盲评，不能当作独立验证结论。
- **复跑与保护**：`run_eval.py` 在有降级/错误时写 `*.invalid.json` 而不覆盖有效结果；`score_eval.py` 在五组不齐或有降级时拒绝出报告；重复运行可用 `--runs N`，或用 `--tag run2` + `merge_runs.py` 合并。复跑命令见 [`eval/results/README.md`](eval/results/README.md)。

## 真人研究与作品集

- **作品集案例**：[`docs/portfolio/case-study.md`](docs/portfolio/case-study.md)（整合问题、取舍、方案、真实离线评测、badcase、迭代与下一步）。
- **研究总览**：[`research/README.md`](research/README.md)：3 位美业从业者专家评审 + 5–8 位目标消费者可用性测试的协议、招募话术、知情同意、刺激材料、空白表、CSV 与汇总脚本。
- **真实与模拟严格分层**：离线评测是真实运行；`research/*/simulated_*` 是 **AI 模拟预演（非真人）**，只用于彩排，不能当作品集真人证据。真人场次用 `blank_*` 完成后另存 `expert_reviews.csv` / `usability_sessions.csv`，再运行 `analyze.py`；脚本默认拒绝 `SIM-` 编号的数据。
- **当前缺的真人步骤**：3 位专家 + 6 位（5–8 位）消费者尚未进行；不能写“专家认为/用户反馈”。待验证假设见 [`docs/portfolio/research-findings.md`](docs/portfolio/research-findings.md)。

---

## 通知与数据

- 线索与转人工通知默认写入 `data/notify.log`（当前未配置外部通道）；配置后通过后台线程推送并按 `NOTIFY_RETRY_MAX` 重试。`notified=1` 只表示至少一个外部通道成功；仅写日志为 0；**通知正文与日志都先脱敏**（`NOTIFY_INCLUDE_PII=1` 时正文才带完整号码）
- 所有数据在本机 `data/app.db`（SQLite），可在数据看板查看；管理员可通过 `GET /api/data/export` 导出、`DELETE /api/conversations/{id}` 删除该会话的消息/线索/转人工/未解决/渠道映射与事件（删除前请备份）。两者都需要 `X-Reauth-Password` 二次确认并写入 `audit_logs`
- **重置演示数据**：停止服务 → 删除 `data/app.db`、`data/app.db-wal`、`data/app.db-shm`、`data/notify.log`（保留 `knowledge/`）→ `python server.py`
- 清空待审核知识：删除 `data/learned_pending.md`（旧版本遗留的 `knowledge/learned_pending.md` 也已忽略）
- 修改 `knowledge/` 或 `data/learned_pending.md` 后需重启服务，或由管理员调用 `POST /api/knowledge/reload`

---

## 文档

- [需求文档（已确认基线）](docs/requirements.md)
- [架构说明（含数据模型、API、护栏、ADR、测试记录）](docs/architecture.md)
- [给老板的演示脚本 + 异议处理](docs/demo-script.md)
- [离线评测报告（120 条五组对比 × 2 轮 + 方差/token + 5 个 badcase）](eval/report.md)
- [作品集案例（整合版）](docs/portfolio/case-study.md)
- [真人研究套件说明（专家评审 + 消费者可用性测试）](research/README.md)
- [获客短视频开源项目选型与落地建议（MoneyPrinterTurbo）](docs/video-promo/README.md)

---

## 已知限制

1. **鉴权是单实例轻量实现**：只有 admin/agent 两种角色；会话存 SQLite（可吊销、改密即失效），密码为 PBKDF2 哈希，敏感操作有二次确认与审计日志；但**没有账号自助管理、找回密码、MFA、登录失败锁定、跨实例共享会话与限流**。多 worker/多副本部署需要在反代或共享存储层补限流与会话共享。公网部署仍必须加 HTTPS 反代、备份与监控。`AUTH_ENABLED=0` 仅适合本机演示。
2. **抖音仅模拟器验收、未做真实 live 联调**：真实抖音私信需企业号/经营者账号授权、开放平台 `im.direct_message` 权限审核、公网 HTTPS 回调与 OAuth 凭证；本环境无这些凭证。`live` 请求构造用 mock HTTP 单测验证，真实字段如与权限文档/沙箱有差异按 `/api/douyin/status` 与 outbox 错误提示调整。微信、美团私信自动收发仍需官方能力或坐席粘贴建议。
3. **抖音出站规则**：v1 仅处理文本私信（图片/视频/进入会话事件忽略并记录）；`/im/send/msg/` 场景一回复受平台 24 小时 `msg_id` 有效期与条数限制（约 6 条/用户消息），过期/超限会发送失败并记录 outbox；非文本、团购核销、官方留资组件/线索卡片发送不在 v1 范围。
4. **依赖外部模型**：DeepSeek 不可用时自动降级演示模式；已做价格白名单/承诺校验，但真实上线仍建议抽检与成本监控。
5. **SQLite 单机**：适合单店演示；多店/高并发需迁移服务型数据库与队列。
6. **静态知识**：排班非实时、无库存/锁位；真实预约需接门店排班/预约系统（v2）。
7. **外部通知通道**：代码支持三种通道，但未用真实账号做线上联调（仅验证日志兜底与测试接口）。
8. **合规**：真实门店的宣传用语、医美资质、个人信息保护（PIPL）需由甲方与专业顾问复核；当前仅保守口径。抖音渠道文字留资自动识别默认顾客主动提供即视为同意本次预约联系（已在确认语说明用途与不用于营销）；正式上线前建议接入抖音官方留资组件并完善隐私告知/撤回机制。
9. **前端与浏览器安全**：CSP 限制为 self 脚本、`style-src 'unsafe-inline'`；客户公开对话接口没有账号，依赖 128-bit 随机会话 ID、SameSite/Origin 与限流，且返回内容已脱敏；共用电脑请使用登录账号并退出，登录用户的本地会话 ID 会按用户名隔离。
10. **密钥安全**：不要提交 `.env` 或把 API Key 写入文档/截图；`.env` 已 `.gitignore`，生产使用请使用独立密钥并定期轮换。
11. **真人研究尚未完成、评测为开发期自测**：当前没有真实专家评审/真人消费者测试数据；`research/*/simulated_*` 只是 AI 彩排，不能当证据。离线评测仍是作者自建规则断言；`eval/holdout_set.json` 已冻结（24 条、SHA-256 记录在 manifest）但尚未进行第三方盲评；3 位专家 + 5–8 位消费者真人场次完成前，不能对外引用“专家/用户结论”。

---

## 版本能力边界与 v2 范围（未实现）

> 为避免与 v1.3 已实现能力混淆，这里明确列出**尚未实现、仍在 v2 范围**的能力：

1. **抖音 live 未真实联调**：v1.3 交付的是官方协议适配层 + 本地 simulator；真实 `live` 所需的 access_token 刷新、24 小时会话窗口/条数限制实测、公网 HTTPS 回调与真实发送，均未完成（当前用 mock HTTP 单测覆盖）。
2. **通知通道未真实联调**：企业微信群机器人 / PushPlus / Server酱 的代码、重试与送达语义已实现，但**未用真实账号做线上联调**；当前验证的是“未配置走日志”与 mock 路径。
3. **实时排班/预约锁位未实现**：`knowledge/schedule.md` 是静态排班知识，不是实时查询；预约锁位、改期、取消需接门店排班/预约系统（v2）。
4. 其他 v2 建议：微信/美团官方渠道接入、真实知识库导入与后台审核工作流、账号自助管理/MFA/登录审计、公网部署与多租户计费。

## 下一阶段（v2 建议）

1. **抖音真实 live 落地**：用门店企业号/开放平台权限完成回调验签、发送 sandbox 联调与上线；后续接抖音官方留资组件/团购券核销、图片消息、进入会话欢迎语、失败重试与监控告警
2. 微信/美团官方渠道接入（企业微信客服官方 API / 美团商家客服），个人微信保持坐席助手复制发送
3. 真实知识库导入与后台审核工作流（老板自己改价目/活动/FAQ）
4. 预约 Agent（实时排班查询、锁位、改期、取消）
5. 账号数据库/MFA/登录审计、隐私请求工单（查询/更正/删除已有基础接口）、线索跟进状态流转
6. 公网部署（服务器/HTTPS/备案/监控告警）与多租户/计费（若复制到多家门店）

---

## License

本项目采用 [MIT License](LICENSE)。演示品牌、门店、价格、人员与对话均为虚构/模拟内容，不代表任何真实商家。
