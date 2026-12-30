# 悦颜美肌 AI 智能客服 v1.3 架构说明

- 版本：v1.3（2026-12-30）
- 代码位置：仓库根目录（clone 后的 `yueyan-ai-customer-service/`）
- 运行形态：本机单进程、单命令、零第三方依赖

---

## 1. 设计原则

| 原则 | 落地方式 |
|---|---|
| 今天能跑、预算最低 | Python 3.11 标准库（`ThreadingHTTPServer` + `sqlite3` + `urllib`），无 pip/npm 依赖；前端原生 HTML/CSS/JS，无构建、无 CDN、可离线 |
| 不编造、可护栏 | 只依据检索到的知识库；回复后置校验（价格白名单/折扣/承诺/免费词）；高不确定性强制兜底；连续 2 次未解决转人工 |
| 红线前置 | 投诉/退款/医学/明确要求人工等硬触发在调用模型之前由规则拦截，直接给固定安全话术并转人工 |
| 降级可用 | 无 API Key、`--demo` 或 DeepSeek 异常时自动切到本地知识库演示模式，所有业务流程仍可演示 |
| 本机优先 | 默认只监听 `127.0.0.1`；数据在本地 SQLite；日志在本地；通知可配置、失败降级本地日志 |
| 可观测 | 数据看板（KPI/Top 榜/最近线索/对话）、模型状态徽标、后台日志、`notify.log` |
| 先校验后展示 | 服务端对 DeepSeek 用流式接收，但整段收集并做后置校验后才返回给前端；不把未校验内容直接展示给顾客 |

---

## 2. 总体架构

```
┌────────────────────────────── 浏览器（同一服务静态托管） ──────────────────────────────┐
│  客户对话页 /             坐席工作台 /agent              数据看板 /dashboard              │
│  · 聊天 UI / 留资卡         · 会话列表 + 详情 + 回复        · KPI / 趋势 / Top 榜           │
│  · CSAT 卡 / 隐私声明       · 粘贴建议 / AI 总开关          · 最近线索 / 最近对话            │
│  · 2.5s 轮询会话状态         · 2.2s 轮询详情 / 4s 列表       · 8s 轮询                       │
└───────────────────────────────────────┬──────────────────────────────────────────────┘
                                        │ JSON API（同源，CSP 限制）
┌───────────────────────────────────────▼──────────────────────────────────────────────┐
│                        server.py → app/api.py（ThreadingHTTPServer）                  │
│  静态资源 · /api/meta · 会话/消息/留资/CSAT/结束 · 坐席接管/回复/释放/关闭/收录/建议 · 看板 │
└───────────────────────────────────────┬──────────────────────────────────────────────┘
┌───────────────────────────────────────▼──────────────────────────────────────────────┐
│                       app/chat.py（对话与业务编排层，核心）                              │
│  会话状态机 · 规则硬触发 → 检索 → 拼 Prompt → DeepSeek/演示 → 解析标记 → 后置校验          │
│  → 未解决计数/转人工 → 留资 → CSAT → 结束 → 通知 → 知识回流                              │
└──────┬─────────────────┬──────────────────┬──────────────────┬──────────────────────┘
       │                 │                  │                  │
┌──────▼──────┐  ┌───────▼───────┐  ┌──────▼──────┐  ┌────────▼────────┐
│ guardrails  │  │ knowledge.py  │  │  llm.py     │  │ store.py / db.py│
│ PII 脱敏    │  │ 加载/切块      │  │ DeepSeek    │  │ SQLite 数据库   │
│ 硬触发规则  │  │ BM25 + 别名    │  │ 流式接收    │  │ 会话/消息/线索  │
│ 回复校验    │  │ 格式化上下文   │  │ 健康状态    │  │ 转人工/未解决   │
│ 标记解析    │  │ 演示正文       │  │ 失败降级标志 │  │ 设置/统计       │
└─────────────┘  └───────────────┘  └─────────────┘  └─────────────────┘
       │                 │                  │                  │
       ▼                 ▼                  ▼                  ▼
  红线/价格白名单    knowledge/*.md/json   api.deepseek.com    data/app.db（WAL）
                                                             │
                                              ┌──────────────▼──────────────┐
                                              │ notify.py                    │
                                              │ 企业微信群机器人 webhook       │
                                              │ PushPlus / Server酱（可选）    │
                                              │ 始终写 data/notify.log         │
                                              └──────────────────────────────┘
```

---

## 3. 模块清单

| 文件 | 职责 |
|---|---|
| `server.py` | 启动入口；参数（`--host/--port/--demo`）；日志（`data/server.log` + 控制台）；建库、加载知识库、打印地址与状态；绑定失败提示 |
| `app/api.py` | HTTP Handler：静态文件、路由、JSON 读写、统一错误结构、安全响应头（CSP 等）、请求体大小限制；角色鉴权、Origin/CSRF、限流、`/api/health`、导出/删除/重载/用量接口 |
| `app/auth.py` | HMAC-SHA256 签名 HttpOnly 会话 Cookie（含角色/用户名/过期/CSRF）、登录校验、会话与 CSRF 验证 |
| `app/chat.py` | 业务编排：会话创建、消息处理、硬触发拦截、**需求推荐**、检索+Prompt、DeepSeek/演示、标记解析、回复校验、连续未解决、转人工、留资校验与确认、CSAT、结束、坐席操作、AI 总开关、建议回复、知识回流、测试通知、看板/元信息 |
| `app/recommend.py` | 需求识别与推荐：加载 `recommendations.json`；否定识别/语境消歧/多需求/明确项目防劫持；生成推荐方案+推荐项目；为 DeepSeek 组装推荐参考；本地确定性推荐文案；回复是否包含推荐项目校验；把推荐项目卡并入检索上下文 |
| `app/douyin.py` | 抖音私信通道适配：配置状态、`X-Douyin-Signature` 验签、challenge、事件解析（`im_receive_msg`/经方向过滤的 `im_send_msg`）、事件去重、模拟器入站、会话/事件/出站 outbox、出站清洗、`/im/send/msg/` 发送与响应处理 |
| `app/guardrails.py` | PII 脱敏（手机号含空格/横杠、身份证、微信/vx/V信/wx）；`mask_contact`；硬触发（医学/投诉/人工）；安全固定话术；分句级就近否定；价格白名单/折扣/疗效承诺/免费词；内部标记解析 |
| `app/knowledge.py` | 加载 `projects.json` 与 Markdown；项目卡格式化；FAQ/文档按 `##` 切块；中文二元组 tokenizer + 停用词；BM25 索引；只保留 `alias in query` 方向 + 覆盖率门槛；价格白名单只取结构化字段；`stats()`/热重载 |
| `app/llm.py` | DeepSeek OpenAI 兼容客户端；`stream: true` + `include_usage`；`complete()` 聚合、上下文裁剪、超时重试、熔断；`usage_snapshot()` 统计 token/成本；`get_mode()` 决定 deepseek/demo |
| `app/demo_bot.py` | 无模型/失败的本地回复：小谈话识别；清洗 Markdown/内部标记后的知识库正文；可传入 KB 做护栏校验，失败用安全兜底 |
| `app/notify.py` | 通知通道实现：企业微信/PushPlus/Server酱；退避重试；`ok` 只由外部通道送达决定；日志副本脱敏；`send_async` 后台线程 + 回调 |
| `app/store.py` | 数据访问：会话/消息/线索/转人工/未解决/设置 CRUD；`is_demo`/`version`；SQL 聚合看板；渠道事件脱敏/TTL；PIPL 导出与删除 |
| `app/db.py` | SQLite 连接与建表；WAL；线程写锁；`ensure_db()` 支持切换 DB 路径并迁移 `is_demo`/`version` 列 |
| `app/config.py` | 读取 `.env`；路径、端口、模型、通知、鉴权、限流、上下文/成本、重试/熔断、品牌、营业时段、渠道、隐私版本常量 |
| `app/utils.py` | Asia/Shanghai 时间格式化；会话 ID 生成；`is_after_hours()`（<10 或 ≥22）；JSON、截断 |
| `static/login.html` + `assets/login.js` | 员工登录页：角色登录、错误提示、`next` 安全跳转；未启用鉴权时可直接进入管理端 |
| `static/index.html` + `assets/chat.js` | 客户对话页与交互（含推荐卡、留资、CSAT；页面隐藏暂停轮询、登录用户会话 ID 绑定、API 超时） |
| `static/agent.html` + `assets/agent.js` | 坐席工作台与交互（含抖音通道状态卡、人工回复出站到抖音） |
| `static/dashboard.html` + `assets/dashboard.js` | 数据看板与交互 |
| `static/douyin.html` + `assets/douyin.js` | 抖音私信模拟器：模拟抖音新客发私信、会话回显、通道状态/缺口、出站记录 |
| `static/assets/common.js` | 通用请求封装（Cookie/CSRF/AbortController 超时）、安全 Markdown、toast、复制、时间格式化、状态/渠道样式、手机号校验/脱敏辅助 |
| `static/assets/style.css` | 统一设计系统（暖米色 + 豆沙玫瑰 + 淡金），三端共用，响应式 |
| `knowledge/*` | 见需求文档 5.5；`redlines.md` 不进入可检索 chunk，仅始终加入系统提示词；待审核知识默认在 `data/learned_pending.md`，不进入检索 |
| `tests/test_core.py` | 41 项核心业务单测 |
| `tests/test_security.py` | 40 项鉴权/CSRF/护栏/PII/通知/并发接管/抖音安全回归（总计 81 项） |
| `tests/browser_e2e.mjs` | 基于 Chrome DevTools Protocol 的真实浏览器端到端走查（无第三方依赖） |
| `tests/reco_ui_test.mjs` | 推荐方案/推荐项目卡片真实浏览器 UI 走查（不传 CONV_ID 时自动新建会话，发送“想了解一下项目，最近脸很干”，校验推荐卡、无自动弹表单、CTA 预选推荐项目、0 控制台错误） |
| `tests/douyin_ui_test.mjs` | 抖音私信模拟器 UI 走查：新客需求推荐→团购口径→留手机号自动留资→坐席台人工回复→模拟器轮询收到；0 控制台错误；产出 douyin-*.png / agent-douyin.png |

---

## 4. 数据模型（SQLite，`data/app.db`）

```
conversations
  id TEXT PK              -- c_xxxxxxxx
  channel TEXT            -- 网页演示/微信私信/抖音私信/美团咨询
  status TEXT             -- bot | human | closed
  created_at / updated_at TEXT（Asia/Shanghai 'YYYY-MM-DD HH:MM:SS'）
  handoff_reason TEXT     -- 最近一次转人工触发原因
  handed_off INTEGER      -- 0/1 统计转人工率
  intent TEXT             -- 最近意向项目（检索项目命中或留资更新）
  lead_form_shown INTEGER -- 自动弹出留资卡只弹一次
  unresolved_count INTEGER-- 连续未解决次数（0/1/2）
  csat INTEGER NULL       -- 1..5
  csat_at TEXT
messages
  id INTEGER PK, conversation_id, role(user|assistant|human), content
  sources TEXT(JSON 列表：参考的知识条目标题)
  meta TEXT(JSON)         -- kind: greeting|ai|guardrail|lead_confirmation|closing|human_takeover|human_reply|ai_disabled|ai_resumed 等
  created_at TEXT
leads
  id PK, conversation_id, name, contact_type(手机号|微信号), contact, project,
  contact_time, channel, consent(1), note, status('待跟进'),
  notified(0/1), notify_channels, created_at
handoffs
  id PK, conversation_id, trigger, detail, notified, notify_channels,
  status(pending|accepted|done), created_at
unresolved
  id PK, conversation_id, question(已脱敏), reason, created_at
settings
  key PK, value           -- ai_enabled: '1' | '0'
channel_sessions（外部渠道会话映射）
  channel + external_user_id PK, external_conversation_id, conversation_id,
  external_user_name, last_inbound_message_id, last_event_at, created_at, updated_at
channel_events（入站事件与去重）
  id PK, channel, event_key UNIQUE, event_type, external_user_id, external_message_id,
  conversation_id, payload, status(received|processed|ignored|failed), note, created_at, processed_at
channel_outbox（外部渠道出站发件箱）
  id PK, channel, conversation_id, to_user_id, conversation_ref(conversation_short_id),
  reply_msg_id(入站 server_message_id), text, status(pending|simulated|sent|failed),
  error, external_message_id, created_at, sent_at
```

索引：`messages(conversation_id, id)`、`leads(conversation_id, id)`、`handoffs(conversation_id, id)`、`channel_sessions(conversation_id)`、`channel_outbox(conversation_id, id)`。
WAL 模式；写操作进程内 `RLock` 串行化；读可并发。所有时间为 Asia/Shanghai 本地时间字符串（便于展示与日期比较）。

### 会话状态机

```
            ┌────────── 坐席点击“切回 AI”（AI 总开关开启）──────────┐
            ▼                                                      │
[bot AI 接待中] ──硬触发/AI标记/连续2次未解决/留资提交/总开关关闭/坐席接管──▶ [human 人工服务中]
      │                                                                     │
      │ 客户点“结束咨询” / 坐席“结束会话”                                      │ 客户点“结束咨询”/坐席“结束会话”
      ▼                                                                     ▼
[closed 已结束] ◀───────────────────────────────────────────────────────────┘
```

- `bot`：AI 自动回复；客户消息→模型/演示；不展示人工输入框（坐席需先接管）
- `human`：AI 暂停；客户消息只入库；坐席台可回复，客户页轮询看到
- `closed`：客户不能再发（后端 409）；仍可对未留资/未评价补交留资与 CSAT（前端结束卡片）
- `handed_off` 一旦为 1 保留（转人工率统计不从释放回 AI 而回退）

---

## 5. 对话处理流程

### 5.1 创建会话 `POST /api/conversations`

1. 校验渠道（不在白名单则默认“网页演示”）。
2. 读取 `ai_enabled` 与当前时段（`is_after_hours()`：<10:00 或 ≥22:00）。
3. 组装问候语：
   - 正常：明示“我是悦颜美肌·皮肤管理的 AI 助手”+可做什么
   - 非人工时段：加入“现在是非人工服务时间（人工在线 10:00–22:00）…门店上线后会尽快联系您”
   - AI 已关闭：欢迎语 + “AI 自动回复已关闭，请直接留言…”；会话直接 `human`，`handoff_reason='AI 自动回复已关闭'`
4. 写会话、写首条 assistant 消息（meta.kind=greeting），返回完整 state。

### 5.2 客户消息 `POST /api/conversations/{id}/messages`

```
① 校验（非空、≤1000 字、会话存在、非 closed）→ 存 user 消息
② 读取 ai_enabled / 时段；若会话 human → 只入库，返回 state（无 AI 回复）
③ 若 ai_enabled=0（兜底）→ 固定“已记录留言”通知式回复 + 转人工记录
④ 规则硬触发（按顺序：医学 → 投诉 → 人工）：
     固定安全话术（昼/夜两版）→ 存 assistant(meta=guardrail)
     → unresolved 记录 → _trigger_handoff（状态 human + handoff 记录 + 异步通知）
     → 若无留资且自动留资卡未展示过：lead_form_shown=1 + actions 加 show_lead_form
     → 返回 {state, actions, reply}
⑤ 正常问答：
   a. kb.search(content, intent=conv.intent, top_k=4)
      返回 chunks / confident / coverage / top_score / alias_hit
   b. mode = llm.get_mode()：
      deepseek → 构建 system prompt + 最近 16 条历史（PII 脱敏、过滤留资确认）
               → llm.complete(temperature=0.4, max_tokens=650)
               → parse_markers → text/unsure/lead_form/human
               异常 → 记录 llm_error，降级 demo_bot.demo_reply
      demo    → demo_bot.demo_reply（仅从知识库正文拼装）
   c. 后置校验：
      · 若已有 unsure/human 标记：validate_reply（价格/折扣/承诺/免费），不合格则替换 safe_fallback
      · 否则若低置信且非 smalltalk：强制兜底 + unsure（不看模型是否乱答）
      · 否则 validate_reply，不合格 → 替换 safe_fallback + unsure + 丢弃 lead_form
      · 空文本按标记补默认
   d. 连续未解决：unsure → unresolved_count+1 且写 unresolved 表；否则清零
      human 标记 → 写 unresolved（AI 判断需人工：原因）
   e. 决定 handoff_trigger：human 标记优先；否则 uncertain 且连续≥2 → “AI 连续 2 次未解决”
      按需追加转人工提示（昼：“我已帮您转接人工顾问，请稍等。”；夜：非人工时段+已记录）
   f. 非人工时段后缀：若回复未含“非人工服务时间”，统一追加提示
   g. 留资卡：无留资 且 (lead_form 标记 or unsure or 问价/预约/兴趣正则) 且未展示过 → show_lead_form
   h. 若检索命中项目且 confident → 更新 conv.intent 为该项目名
   i. 存 assistant 消息（sources=参考标题、meta.mode/unsure/confidence）
   j. 若 handoff_trigger → _trigger_handoff；若 show_lead → lead_form_shown=1
   k. 返回 {state, actions, reply}
```

> **为什么 DeepSeek 用流式接收却整段返回**：生成过程中可能包含知识库外的金额/承诺；只有完整收集后做 `validate_reply` 与标记解析，才能保证展示给顾客的是已校验内容。前端体验用“正在输入”动画承接 1–2 秒延迟（实测 DeepSeek 约 0.8–1.4 秒/条）。

### 5.3 留资 `POST /api/conversations/{id}/leads`

1. 校验：称呼≤40；联系方式类型白名单；手机号正则 `1[3-9]\d{9}` / 微信号 2–40 无空白；项目必须在知识库 15 项内；时间默认“任意时间”；**consent 必须为真**（否则 400）。
2. 写 leads（channel 自动取会话渠道；status=待跟进）。
3. 更新会话 `intent=project`。
4. 若会话 `bot` → `_trigger_handoff('高意向留资', notify_flag=False)`（置 human、记 handoff，不单独发转人工通知，避免和线索通知重复）。
5. 存 assistant 确认消息（meta=lead_confirmation；此消息不进入模型历史）：昼/夜/已结束三套文案。
6. 异步发送新线索通知（并回写 lead 与关联 handoff 的 notified/notify_channels）。
7. 返回 state + `actions=['lead_submitted']`；前端弹 CSAT（若未评价）。

### 5.4 CSAT / 结束

- `POST /api/conversations/{id}/csat`：整数 1–5；写 `csat`、`csat_at`；更新 updated_at。
- `POST /api/conversations/{id}/end`：若未结束 → status=closed、关闭开放 handoff（done）、追加结束语；返回 `actions`：未评价→show_csat；未留资→show_lead_form（前端仍允许在结束卡片里补交留资/评价）。
- 已结束会话再发消息 → 后端 409 “本次咨询已结束，请开始新的对话”。

### 5.5 转人工 `_trigger_handoff(cid, trigger, detail, notify_flag=True)`

- 会话 closed 或已 human（且已有原因）→ 不重复
- 置 `status=human`、`handed_off=1`、`handoff_reason=trigger`；插入 handoffs；异步生成通知并回写
- 通知报文包含：时间、渠道、原因、说明、已有留资（称呼/类型/联系方式/项目）、最近 3 条顾客原话（脱敏、截断）、会话编号与 `/agent#id` 链接

### 5.6 坐席操作

| 操作 | 端点 | 逻辑要点 |
|---|---|---|
| 接管 | `POST /api/agent/conversations/{id}/takeover` | 仅非 closed；若原为 bot：置 human、记录 handoff（trigger=坐席主动接管，status=accepted）、插入 human 接入招呼；客户页轮询可见 |
| 人工回复 | `.../reply` | 会话必须 human；插入 role=human 消息；开放 handoff 置 accepted；客户页轮询可见 |
| 切回 AI | `.../release` | 必须 human 且 ai_enabled=1；置 bot、清 handoff_reason、unresolved_count=0；开放 handoff 置 done；追加“已切回 AI 助手”提示 |
| 结束 | `.../close` | 置 closed；开放 handoff 置 done；追加结束语 |
| 收录知识 | `.../learn` | 仅 admin；校验长度、剥离内部标记、PII 脱敏并过回复护栏；加锁追加 `data/learned_pending.md`；不自动生效，管理端可 `POST /api/knowledge/reload` |
| 建议回复 | `POST /api/agent/suggest` | 硬触发→固定转人工建议；否则检索+DeepSeek（带“人工坐席辅助”专用 system prompt）/演示→后置校验→返回 reply/sources/must_handoff/unsure/mode；不落库 |

### 5.7 AI 总开关 `POST /api/settings {ai_enabled}`

- 写 settings（持久化）
- 关闭时：遍历所有 `bot` 会话 → 置 human、handed_off=1、handoff_reason='AI 自动回复已关闭'、handoff 记录（pending，不外部推送）、追加禁用提示消息（昼/夜不同），计数 switched
- 开启时：只更新设置；新会话由 AI 接待；已转人工会话保持人工，由坐席决定是否“切回 AI”（关闭状态下 release 被拒绝）
- 前端坐席台与看板轮询 `/api/meta` 同步开关；操作时按钮禁用防连点

---

## 6. Prompt、标记与护栏

### 6.1 System Prompt 结构（正常客服）

1. 身份与时段：悦颜美肌 AI 客服，渠道，当前时间，人工时段/非人工时段提醒
2. 顾客状态：是否已留资、近期意向项目
3. 10 条必须遵守：只依据资料；不编造；不确定输出 `[[UNSURE]]`；不诊断/不承诺疗效；不主动加微/不群发/不泄露；人工/投诉/医学由系统处理并可输出 `[[HUMAN:原因]]`；明示 AI 身份/语气克制少 emoji/不提高内部词；留资引导及 `[[LEAD_FORM]]`；非人工时段必须说明且不承诺马上；退款/赔偿不承诺；简体中文
4. 检索置信提示：高相关只依据条目；低相关除 smalltalk 外只能兜底 + `[[UNSURE]]`
5. `brand.md` 全文（门店基本资料）
6. `redlines.md` 全文（内部红线，不允许引用原文）
7. 检索到的 top 4 片段（标题 + 来源 + 文本，单条最多 1200 字）

坐席建议回复使用另一份 system prompt：以门店顾问口吻起草、不自我暴露为 AI（除非被问）、不输出内部标记、其余红线相同。

### 6.2 内部标记协议

| 标记 | 含义 | 后续动作 |
|---|---|---|
| `[[UNSURE]]` | 模型无法确认 | 清除标记；unresolved+1；写 unresolved；≥2 次转人工；保证引导留资 |
| `[[LEAD_FORM]]` | 建议弹留资卡 | 清除标记；若无留资且未展示过 → show_lead_form |
| `[[HUMAN:原因]]` | 模型判断需人工 | 清除标记；写 unresolved；转人工；回复缺人工说明时补一句 |
| 未识别 `[[...]]` | 保留原文 | 防误删正常内容 |

解析后清理多余空行/行尾空格。前端不再看到任何标记。

### 6.3 后置校验

`guardrails.validate_reply(text, kb)`：

- **价格**：匹配 `¥/￥ + 数字`、`数字 + 元`；归一化后必须属于 `kb.allowed_prices`（来自项目卡 price/original_price 与知识库文本中的 ¥xx/xx元，如 99/128/138/158/168/198/238/298/358/398/1980/2380/6800/7800）。不在白名单 → 失败
- **折扣**：`数字或中文数字 + 折`，短语必须出现在知识库原文（当前知识库没有具体折扣，因此任何“打八折/九折”都会被拦截）
- **疗效承诺**：匹配“保证/包好/包治/根治/永久/百分百/100%/一定能/肯定能/绝对能/无效退款/彻底祛/彻底去/彻底解决/彻底改善/白几个度/立刻见效/马上见效”；若前面 10 字内出现否定词（不承诺/不保证/不宣称/不能/不会/无法/不可/不得/没有/并非/不做/不提供/不参与/绝不/永不/不/无/未/非/别/勿）则放行（如“不能保证根治”允许）
- **未授权免费**：出现“免费/零元/不要钱”且知识库无此词 → 失败（知识库只有“免单/赠品”等否定表述）
- 失败 → `safe_fallback(reason)`：价格类给“价格和优惠需要再确认，不能报错价”；承诺类给“效果因人而异，需到店面诊评估”；其他给统一不确定兜底。并记入未解决、丢弃 lead_form。

`hard trigger` 在模型之前拦截，因此模型没有机会对投诉/退款/医学问题自由发挥；`validate_reply` 是对正常回答（含 `[[HUMAN]]` 回复）的最后一道防线。

### 6.4 小谈话（无需知识库）

`demo_bot.smalltalk_reply` 识别：问候（你好/您好/hi/hello/哈喽/嗨/在吗/有人吗/客服在吗/老板在吗）、感谢（谢谢/感谢/多谢/辛苦了/thanks）、道别/确认（好的/行/嗯/ok/收到/知道了/明白了/没事了/没有了/先这样/再见/拜拜/回头见，可带“谢谢/你/啦/了”）。低置信但判定为 smalltalk 时允许模型自然回复，不强制兜底。

---

## 7. 知识检索（BM25 轻量版）

- **切块**：`projects.json` 每个项目 1 块（15 块）；`brand.md`、`faq.md`、`promotions.md`、`booking.md`、`schedule.md`、`douyin.md` 按 `##` 标题切块（FAQ 32、brand 4、promotions 5、booking 4、schedule 3、douyin 6，共 54 块；**总计 69 块**）
- **不进入检索**：`redlines.md`（始终进 system prompt）、`learned_pending.md`（待审核）、`recommendations.json`（由 `recommend.py` 单独加载与匹配）
- **分词**：小写化；ASCII 字母数字整词；CJK 连续串拆成字符二元组（单字串保留单字）；查询去掉约 70 个高频虚词二元组与常用单字（含“能帮/帮我/帮我/告诉/看看”等客服口头语，避免“能帮我贷款吗”误命中）
- **BM25**：`k1=1.5, b=0.75`；idf = `ln(1 + (N - df + 0.5)/(df + 0.5))`；文档文本含标题（标题实际权重因重复出现略高）
- **项目名/别名加权**：仅看当前用户原始输入；若项目名或任一别名（长度≥2）是输入子串，或输入整体（≥2 字）是某个别名子串 → 该块 `+5.0 + 0.5×别名长度`（处理“小气泡”“拨筋”“肩颈”等短词；也会让“光子嫩肤”在别名移除后正确落到 FAQ 澄清条目）
- **上下文意图**：`combined = intent + " " + query` 一起分词/算分（用于“那这个多少钱”“明天呢”等指代；同时写回 conv.intent）
- **置信度**：`confident = alias_hit 或 (coverage ≥ 0.5 且 top_score ≥ 1.0)`；`coverage = 查询有效 token 在 top 块文档 token 并集中的覆盖率`
- 返回：top 4 chunks（每个带 title/source/text/body/type/project_name/score）、confident、top_score、coverage、alias_hit、tokens
- 演示模式：`confident` 时直接用 top 块 `body`（项目为标准答案 `answer`；FAQ/文档为答案正文，去掉“答：”与 markdown 修饰，截断 520 字）；否则兜底
- **局限与演进**：中文二元组+BM25 对改写/同义词有限（知识库需覆盖常见问法）；知识量大后应换向量检索 + 重排，并把排班静态规则升级为预约 Agent

---

## 7A. 需求识别与推荐（`app/recommend.py`，2026-12-28 新增）

### 7A.1 数据：`knowledge/recommendations.json`

- `generic`：只表达“想了解一下项目/有什么推荐”但没说具体困扰时的通用选项目指引
- `concerns`：13 类高频需求/困扰，每类含：`id`、`name`、`keywords`、`summary`（需求回应）、`plan_name`、`plan_steps`（2–3 步）、`recommendations`（`project`/`reason`/`tag`，项目名必须存在于 `projects.json`）、`caution`（注意事项/就医提示）、`followup_question`（追问）
  - 干燥缺水、出油与黑头、敏感泛红、暗沉气色差、初老细纹、眼周疲劳、颈部护理、背部清洁、肩颈疲劳、放松解压、痘痘困扰、第一次体验、长期保养与卡项
- 所有价格/时长不写在推荐 JSON 里，由 `recommend.py` 从 `projects.json` 实时补齐，保证与项目卡唯一数据源一致

### 7A.2 匹配算法

1. 文本小写化；对每个关键词用 `str.find` 找出现位置；若其前 4 字以否定词结尾（不/没/没有/无/非/未/不是/不太/并不/并没/从不/不觉得/不算/不怎么/不很/没那么/没有那/不常/很少）则忽略（支持“不干，就是有点暗沉”“没有很干，也不紧绷”）
2. 每个命中的关键词得分 `len(keyword)+1`，同关键词只计一次；按（是否泛化需求“放松解压”、得分、最长命中词、配置顺序）排序：具体困扰优先于泛化“放松”，所以“肩颈很酸，想放松一下”→肩颈疲劳为主需求
3. 语境消歧：同时命中 `back_care` 且文本不含脸部词（脸/鼻/t区/额头/下巴/面颊/两颊/颊）时，剔除 `oily_blackhead`（“后背老出油”→背部清洁）
4. 主需求 + 最多 2 个次需求：合并推荐项目（去重、最多 3 个）与注意事项；summary 追加“另外您还提到…一起评估”
5. **明确项目防劫持**：`explicit_projects(text)` 用项目名/别名做子串匹配；若顾客明确点名某项目且它不在本次推荐组合中 → 返回 `None`，走正常项目问答（如“脸很干，小气泡多少钱”→答小气泡价格，不被改写成补水方案）；若点名项目就在推荐组合中（如“敏感肌修护多少钱”“脸干，水光补水多少钱”）→ 保留推荐并以其作为 `intent_project`
6. 没有具体困扰但命中 `_GENERAL_INTENT_RE`（想了解/推荐项目/怎么选/有什么项目…）→ 通用推荐；若同时明确点名项目则不走通用推荐

### 7A.3 与对话编排的集成（`chat.handle_message`）

```
search = kb.search(content, intent, top_k=4)
rec = recommender.build(content)            # None / 需求推荐 / 通用推荐
if rec:
    prompt_search.chunks = [推荐项目卡..., 原检索结果...]（去重，最多6条）
    prompt_search.confident = True          # 推荐场景视为 grounded，不再因 BM25 低置信强制兜底
system prompt += 【需求识别与推荐方案】：需求名称、方案名、步骤、必须提到的推荐项目（名称/价格/时长/理由）、注意事项、追问；
                 要求先回应需求→2–3 步方案→1–3 个具体项目→追问/邀请留资；不得输出 [[UNSURE]]/[[LEAD_FORM]]
DeepSeek 正常生成 → 解析标记 → 现有价格/折扣/承诺/免费校验
rec 后置保障（非 HUMAN 场景）：
   若模型输出 unsure / 空文本 / 没提到任何一个推荐项目 → 使用 recommender.render_reply(rec)（确定性文案，同样过护栏）
conv.intent = rec.intent_project（或推荐首个项目）
assistant 消息 meta.recommendation = rec（完整结构化推荐，存 SQLite，可随 state/poll 持久化）
留资动作：rec 场景仅当 unsure 或明确问价/预约/体验（_EXPLICIT_BOOKING_RE，如 多少钱/预约/体验/套餐/办卡/几点能约）时自动弹留资卡；
         纯需求陈述（“想了解项目，最近脸很干”）不自动弹大表单，由推荐卡上的 CTA 引导
```

- 坐席建议回复 `suggest_reply` 走同样的需求识别与推荐注入；模型未提到推荐项目时用确定性推荐文案兜底；返回结果附带 `recommendation`
- 真实模型回复保持自然口吻（可自由组织语言）；结构化卡片由 `meta.recommendation` 渲染，两者信息一致
- 硬触发（医学/投诉/人工）依然在推荐之前拦截；痘痘困扰推荐带“需评估”标签与就医提示，不做治疗承诺
- 无 Key/`--demo`/DeepSeek 失败：直接使用 `recommender.render_reply(rec)`，所有业务流程仍完整

### 7A.4 推荐文案示例（确定性兜底，节选）

```
结合您说的「干燥缺水」，给您一个日常保养建议：
推荐方案：先集中补水，再做日常保湿维稳
1. 先做一次集中补水修护：温和清洁 + 补水导入 + 锁水敷膜…
2. 之后按周期做日常补水：…
3. 回家做好保湿和防晒：…
推荐项目：
- 深层水润修护护理 ¥358/次，约 60 分钟：适合明显干燥、起皮、紧绷的状态…［重点推荐］
- 水光焕亮补水护理 ¥238/次，约 50 分钟：无创补水导入…［日常维稳］
需要注意：如果除了干，还有明显红肿、瘙痒、刺痛…先暂停护理并到正规医院皮肤科就诊…
您主要是洗完脸很快就紧绷，还是最近换季/熬夜后开始干、甚至会起皮？…
以上为日常保养建议，不构成诊断或疗效承诺；具体方案以到店评估为准。
```

### 7A.5 推荐卡片（客户页）

- 数据来源：`assistant` 消息 `meta.recommendation`（SQLite 持久化，刷新/轮询后仍在）
- 展示：`为你推荐 · 需求匹配` + 需求标签 + 推荐方案名 + 需求回应 + 方案思路（步骤）+ 推荐项目（名称/价格/时长/理由/标签）+ 注意事项 + 追问 + 免责声明 + “预约 / 留资”按钮
- 交互：点击 CTA 打开留资卡并自动预选首个推荐项目（`state.prefillProject`）；已留资显示“已留资，门店同事会联系您”；已结束不显示 CTA
- 滚动：推荐回复较长时自动滚动到该条 assistant 消息顶部；留资卡/CSAT 卡滚动到底并二次校正，避免被输入栏遮挡
- 坐席台：含推荐的 AI 消息显示“含推荐方案”标签，来源参考含推荐项目卡

### 7A.6 已知边界

- 关键词映射对全新/极少见表达可能漏匹配；未命中时仍走原有检索+兜底（兜底也会引导留资/转人工），知识库持续补充即可扩展
- 推荐为日常保养建议，不替代到店面诊或医疗诊断；复杂/多症并发由到店评估或人工处理

---

## 7B. 抖音私信渠道接入（`app/douyin.py`，2026-12-28 新增）

### 7B.1 接入原则与协议

- 只走抖音开放平台官方能力：**经营私信 Webhook 入站 + `POST https://open.douyin.com/im/send/msg/` 场景一回复**；不接个人号外挂、不爬取、不做主动私信/群发。
- 协议依据（截至本次实现时检索到的公开资料，最终以抖音开放平台当前权限文档/沙箱为准）：
  - Webhook 配置校验：`{"event":"verify_webhook","content":{"challenge":"..."}}` → 原样返回 `{"challenge":"..."}`
  - 内容验签：Header `X-Douyin-Signature = sha1(DOUYIN_CLIENT_SECRET + rawBody)` 十六进制；失败 401，不进入编排
  - 事件：`im_receive_msg`（收到私信；scope `im.direct_message`）；兼容 `im_send_msg`（发送私信）但需配置 `DOUYIN_OPEN_ID` 做方向过滤，忽略经营者自身回声；`im_enter_direct_msg` 等其它事件 v1 记录 ignored
  - 私信文本字段兼容：`content.text` / 嵌套 `content` / JSON 字符串 / `message_type=text`；`conversation_short_id`、`server_message_id`、`from_user_id`、`to_user_id`、`create_time`、`user_infos`（昵称）
  - 出站：`POST {DOUYIN_API_BASE}{DOUYIN_SEND_PATH}`（默认 `https://open.douyin.com/im/send/msg/`），Header `access-token: DOUYIN_ACCESS_TOKEN`，查询参数 `open_id=DOUYIN_OPEN_ID`；请求体：`to_user_id`、`conversation_id`（=conversation_short_id）、`msg_id`（=入站 server_message_id）、`scene=im_reply_msg`、`message_type=text`、`content={"text":"..."}`（或 `DOUYIN_SEND_CONTENT_MODE=string` 时 JSON 字符串）
  - 平台限制（适配层按此处理）：文本 ≤1000 字、不能包含链接；场景一 `msg_id` 约 24 小时有效、用户未发下一条前回复条数有限（约 6 条）；超出/过期由 outbox 标记 failed 并记录错误，不静默丢失

### 7B.2 配置与模式

| 环境变量 | 说明 |
|---|---|
| `DOUYIN_MODE` | `simulator`（默认，本地模拟器走完整适配，不调用真实接口）/ `live`（真实 Webhook + 真实发送）/ `off` |
| `DOUYIN_CLIENT_KEY` / `DOUYIN_CLIENT_SECRET` | 开放平台应用凭证；`client_secret` 用于 Webhook 验签（不打印、不返回前端） |
| `DOUYIN_ACCESS_TOKEN` / `DOUYIN_OPEN_ID` | 经营者抖音号 OAuth 授权得到的 access_token 与 open_id |
| `DOUYIN_API_BASE` / `DOUYIN_SEND_PATH` / `DOUYIN_REPLY_SCENE` | 默认 `https://open.douyin.com`、`/im/send/msg/`、`im_reply_msg` |
| `DOUYIN_SEND_CONTENT_MODE` | `object`（默认）或 `string`，适配不同版本接口对 content 字段的形态要求 |
| `DOUYIN_SIMULATOR_ENABLED` | 默认 simulator 开启、live 关闭；live 下如要保留模拟器可显式设 1（不建议公网开启） |

- `/api/douyin/status` 返回：mode、simulator_enabled、signature_required、configured 四个布尔项、ready_for_live、missing_for_live、send_endpoint、reply_scene、最近 outbox/events（不含任何密钥明文）
- Webhook 路径：`/api/channels/douyin/webhook`（别名 `/webhook/douyin`）；需要公网 HTTPS（生产需反代/域名；本机 127.0.0.1 收不到抖音回调）
- 验签策略：配置了 `DOUYIN_CLIENT_SECRET` 就必须带正确签名；未配置 secret 时仅非 live 模式（本地 simulator/开发）放行；`live` 且无 secret 一律 401

### 7B.3 数据库与状态流

```
抖音 Webhook / 模拟器
  → 验签 → 解析 challenge 或 message
  → channel_events INSERT（event_key=server_message_id 或字段哈希，唯一）→ 重复直接 200 duplicate
  → 过滤：事件类型、from_user（自身回声）、文本/非文本
  → chat.ingest_channel_message(channel="抖音私信", from_user_id, conversation_short_id, text, server_message_id, nickname)
       ├─ channel_sessions 查 from_user → 未关闭的 conversation；无则新建 conversation（无网页 greeting）
       ├─ upsert channel_sessions（conversation_id, conversation_short_id, last_inbound_message_id, nickname）
       ├─ chat.handle_message(cid, text)  ← 正常 AI/硬触发/推荐/人工模式逻辑；real_douyin prompt
       │     └─ 每条助手/人工消息 → _dispatch_channel_outbound → douyin.dispatch_messages
       │           → channel_outbox(pending) → simulator: simulated / live: 后台线程 send_outbox_entry
       └─ 文本里检测手机号/微信号 → 自动建 lead → 若 bot 则转人工(高意向留资) → 脱敏确认消息 → 出站 → 异步通知
  → channel_events 状态 processed / ignored / failed（记录 conversation_id / note）
```

- 同一 `from_user_id` 在会话关闭后再发消息 → 新建内部 conversation 并更新 `channel_sessions` 映射（旧记录保留）
- 一用户一条私信只触发一次 AI；重复 Webhook（平台重试）不会重复回复；同会话同联系方式不重复建线索
- 未配置 `DOUYIN_OPEN_ID` 且收到 `im_send_msg` 时无法判断方向 → 安全忽略并记事件 note（推荐订阅 `im_receive_msg` 即可）
- 非文本/进入会话等事件只入库记录 ignored，不回复（v1 范围）

### 7B.4 出站清洗与发送

- `prepare_outbound_text`：移除 `[[...]]` 内部标记、markdown 链接/普通链接、反引号；只去成对 `**bold**`、保留 `138****8000` 这类掩码星号；`-`/`*` 列表转 `•`；把“手机号或微信号/或微信号”兜底替换为手机号；去掉剩余“微信号 + ID”片段；压缩空行；>1000 字截断加 `…`
- `build_send_payload(entry)`：`to_user_id` / `conversation_id` / `msg_id` / `scene` / `message_type=text` / `content`；`DOUYIN_SEND_CONTENT_MODE=string` 时 `content` 为 `json.dumps({"text": ...})`
- `send_outbox_entry`：检查 access_token/open_id 与会话上下文 → 发 HTTPS 请求 → 解析 `data/extra.error_code`，非 0 记 failed+描述；成功记 `sent` + 外部 msg_id；HTTP/网络异常记 failed；不抛出到业务线程
- 后台发送不阻塞 webhook 响应；`dispatch_messages` 在 simulator 模式同步标 simulated（便于测试/模拟器立即可见），live 模式起线程顺序发送
- 触发范围：`handle_message` 的 AI/硬触发/禁用提示回复、文字留资确认、`takeover` 人工接入招呼、`agent_reply`、`release`、`agent_close`、`end_conversation` 结束语、`set_ai_enabled(false)` 通知——仅当会话存在 `channel_sessions` 映射（即真实/模拟器接入的抖音会话）时出站；Web 演示页的“抖音私信”渠道不会外部发送

### 7B.5 抖音场景 Prompt 与自动留资

- `_douyin_channel_guidance(real_douyin)` 追加到所有 `channel=抖音私信` 会话的 system prompt（Web 演示页抖音渠道也用简化版；真实接入传 real_douyin=True，要求不输出 `[[LEAD_FORM]]`、不引导加微信、不发送链接/二维码、可请顾客留手机号仅用于预约回电并走官方预约/留资入口）
- 坐席 `suggest_reply(channel="抖音私信")` 使用渠道专用 `_build_suggest_prompt` 与抖音语气/口径；`render_reply(rec, douyin=True)` 的确定性推荐兜底文案把“留手机号或微信号”改为“留手机号（仅用于本次预约回电）或通过抖音官方预约入口登记”
- 新客倾斜：Prompt 要求第一句自报“我是悦颜美肌的 AI 助手”、2–4 句口语化；问价/项目/第一次来优先告知新客体验套餐 ¥99；团购/团购券/直播间价格没有知识库依据时不编造，以门店抖音主页/来客页面为准并转门店确认；`knowledge/douyin.md` 提供对应 FAQ
- 文字自动留资（`ingest_channel_message` → `_extract_contact_from_text` → `_auto_create_lead_from_text`）：
  - 手机号：允许空格/连字符，归一化后 `1[3-9]\d{9}`；微信号：`微信(号)?/vx/V信/wx(是|为|:|：)? ID`（ASCII 5–19 位起）；同一分句含“朋友/同事/他/她”等第三方标记且无“我/本人手机号”时跳过，避免误收他人联系方式
  - 线索字段：name=抖音昵称、contact_type/contact、project=当前消息点名项目（`recommender.explicit_projects`）优先否则 conv.intent、channel=抖音私信、consent=1、note=自动识别
  - 处理：识别到**本人新联系方式**时不再走普通问答（避免 E120 “先兜底再确认”）；先存 user 消息 → 若 bot 则 `_trigger_handoff("高意向留资", notify_flag=False)` → 追加 `lead_confirmation` 消息（掩码号码、用途说明、非人工时段说明）→ 出站 → `_notify_lead_async` 通知门店（沿用已有通知通道）
  - 去重：`get_lead_by_contact(cid, contact)` 存在则不再建线索/不再发确认

### 7B.6 模拟器与页面

- 前端 `/douyin-sim`（[static/douyin.html] + [static/assets/douyin.js]）：模拟用户 ID/昵称可切换、快捷问题、气泡对话、正在接待状态、已留资 chip、通道状态卡（模式/模拟器开关/是否需验签/live 就绪/缺失凭证）、最近出站记录（模拟发送/已发送/失败+错误）、真实接入步骤清单
- API：`POST /api/douyin/simulate {user_id,text,nickname?,conversation_id?,message_id?}` → 构造与 Webhook 同构的 `im_receive_msg` 事件（server_message_id 默认 `sim_<uuid>`，conversation_short_id 默认 `sim_conv_<user_id>`）→ 走同一 `parse_event → record_event → _process_recorded_event → ingest → outbox`；返回 `{ok, kind, conversation_id, reply, lead, actions, outbox, state}`
- `GET /api/douyin/simulate/session?user_id=...` 返回该模拟用户当前内部 state（供页面轮询人工回复）；`GET /api/douyin/status` 返回通道状态与最近 outbox/events
- live 模式默认 `DOUYIN_SIMULATOR_ENABLED=0`，模拟器端点返回 403、页面禁用并提示

### 7B.7 已知限制

- **未做真实抖音线上联调**：当前环境无企业号/开放平台凭证与公网 HTTPS 回调；`live` 请求构造与响应处理由 7 个抖音单测（含 mock HTTP）验证，全链路由模拟器验证。上线前必须按开放平台当前权限文档/沙箱确认字段（尤其 `content` 形态，可切 `string`）与回调验签。
- 仅文本私信；不处理图片/视频/进入会话自动欢迎；不做主动私信/群发、团购核销、官方留资/线索卡片；场景一 24h/条数限制导致失败时 outbox 记 failed，不自动改走其它场景
- 文字自动留资默认“顾客主动提供即同意本次预约联系”，正式上线建议走抖音官方留资组件并完善隐私告知；同一用户跨会话以最近一次会话为准，历史归档仍保留在旧 conversation
- v1.3 有 admin/agent 登录 + 服务端可吊销会话 + PBKDF2 密码哈希 + 登录/登出审计 + CSRF/Origin/限流，但无账号自助管理/MFA/登录失败锁定；真实 live 需公网 HTTPS/反代，上线前仍要替换示例密码、加监控与更完整的身份体系。Webhook 独立于管理端登录但强制验签，simulator/live 一致。

---

## 8. 通知通道

| 通道 | 配置 | 请求 | 成功判定 | 备注 |
|---|---|---|---|---|
| 企业微信群机器人 | `WECOM_WEBHOOK_URL` | POST JSON `{"msgtype":"text","text":{"content":"标题\n正文"}}` | 响应 `errcode==0` | 首选；在企微群添加机器人获得 webhook；群成员可在企业微信/微信插件查看 |
| PushPlus | `PUSHPLUS_TOKEN` | POST `https://www.pushplus.plus/send` JSON `{token,title,content,template:"txt"}` | `code==200` | 微信扫码登录获取 token；推到个人微信服务号 |
| Server酱 | `SERVERCHAN_SENDKEY` | POST `https://sctapi.ftqq.com/{key}.send` 表单 `{title,desp}` | `code==0` | 推到个人微信 |
| 日志兜底 | 无需配置 | 追加 `data/notify.log` | 写成功即 ok | **无论如何都会写**；外部失败时也自动降级日志，不影响对话 |

- 网络超时 8 秒；通知在后台 daemon 线程发送；完成后更新 leads/handoffs 的 `notified` 与 `notify_channels`
- 外部通道全部失败时 `notified=1`（因日志兜底成功），`notify_channels` 显示“日志”
- 未配置外部通道时 `/api/meta` 返回 `notification_mode: "日志（未配置外部通道）"`；坐席台显示并可用测试按钮验证
- 当前 `.env` 未配置任何外部通道；测试通知与所有线索/转人工均写入 `data/notify.log`（已验证）

---

## 9. HTTP API 一览

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/`、`/index.html` | 客户对话页 |
| GET | `/agent` | 坐席工作台 |
| GET | `/dashboard` | 数据看板 |
| GET | `/douyin-sim`（`/douyin`） | 抖音私信模拟器页面 |
| GET | `/assets/*` | 静态资源（限制在 static/assets 内） |
| GET | `/api/meta` | 品牌、时段、AI 开关、模型状态/错误、项目列表、通知模式、隐私版本、服务器时间 |
| GET | `/api/conversations/{id}` | 会话完整 state（conversation/messages/leads/lead/after_hours/ai_enabled/llm_mode） |
| POST | `/api/conversations` | `{channel}` 新建会话；返回 state |
| POST | `/api/conversations/{id}/messages` | `{content}` 客户发消息；返回 `{state, actions, reply}`；若命中需求推荐，state 中最后一条 assistant 的 `meta.recommendation` 含完整推荐方案/推荐项目/注意事项 |
| POST | `/api/conversations/{id}/leads` | 留资；校验字段；返回 `{state, lead_id, actions}` |
| POST | `/api/conversations/{id}/csat` | `{score:1..5}` 评分；返回 state |
| POST | `/api/conversations/{id}/end` | 客户结束咨询；返回 `{state, actions}`（show_csat / show_lead_form） |
| GET | `/api/agent/conversations` | 坐席会话列表（含最后消息、消息数、留资数/称呼/项目） |
| POST | `/api/agent/conversations/{id}/takeover` | 坐席接管；返回 state |
| POST | `/api/agent/conversations/{id}/reply` | `{content}` 人工回复；仅 human；返回 state |
| POST | `/api/agent/conversations/{id}/release` | 切回 AI；返回 state |
| POST | `/api/agent/conversations/{id}/close` | 坐席结束会话；返回 state |
| POST | `/api/agent/conversations/{id}/learn` | `{question, answer}` 写入待审核知识；返回 `{ok, path}` |
| POST | `/api/agent/suggest` | `{message, channel}` 生成建议回复；返回 `{reply, sources, must_handoff, unsure, trigger, mode, recommendation}` |
| POST | `/api/settings` | `{ai_enabled}` 切换 AI 总开关；返回 `{ok, ai_enabled, switched, meta}` |
| POST | `/api/notifications/test` | 发送测试通知；返回 `{ok, channels, external, detail}` |
| GET | `/api/dashboard?range=today\|7d\|all` | 看板统计 |
| GET | `/api/dashboard/leads` | 最近线索（最多 100） |
| GET | `/api/douyin/status` | 抖音通道状态：mode/simulator_enabled/signature_required/configured/ready_for_live/missing_for_live/recent_outbox/recent_events（不返回任何密钥） |
| GET | `/api/douyin/simulate/session?user_id=...` | 模拟器：按抖音用户 ID 返回其内部会话 state（messages/lead/status），无会话返回 null |
| POST | `/api/channels/douyin/webhook`（别名 `/webhook/douyin`） | 抖音 Webhook：原始请求体 SHA1 验签；`verify_webhook` 返回 `{"challenge":...}`；消息事件去重后 200 并后台处理（不等待 AI） |
| POST | `/api/douyin/simulate` | 仅模拟器开启时：`{user_id,text,nickname?,conversation_id?,message_id?}` 构造同构入站事件并同步处理，返回 `{ok,kind,conversation_id,reply,lead,actions,outbox,state}` |

**统一错误结构**：`{"error": "中文说明"}`；状态码：400 输入/校验错误、404 不存在、409 状态冲突（已结束/未接管/无法切回）、500 内部错误（日志带堆栈）。请求体上限 64KB；消息/回复上限 1000 字；问题/回答/推荐语等均有长度上限。

> 抖音 Webhook 例外：需要原始请求体做 `X-Douyin-Signature` 验签，读取上限 256KB；验签失败 401；挑战请求不走普通 API 错误结构。模拟器端点仅在 `DOUYIN_SIMULATOR_ENABLED=1` 且非 `live` 默认开启。

**安全响应头**：`Content-Security-Policy`（仅 self 脚本、self+inline style、data 图片；禁止 frame 嵌入）、`X-Content-Type-Options: nosniff`、`Referrer-Policy: same-origin`、`Cache-Control: no-store`。无 CORS 放开。

---

## 10. 前端设计要点

### 10.1 客户对话页

- 桌面：左品牌故事（深豆沙渐变+金色点缀）＋右聊天卡；≤1080px 上下堆叠；≤560px 隐藏部分品牌文案，聊天卡占主要视口
- 聊天区：消息列表 + 卡片区分离——轮询只重绘消息，不丢失留资表单输入（表单/CSAT 卡在独立 `#cards` 容器）
- 轮询 2.5s：`signature(state)` 比对（updated_at/status/csat/lead/消息数/最后消息id/时段/AI开关），只有变化才应用并重绘；发送中暂停轮询避免竞争
- 发送：乐观插入临时用户气泡 + 正在输入动画 → POST → 用返回 state 重绘替换 → 处理 actions（show_lead_form / show_csat）→ 滚动到底
- 留资：客户端预校验（项目/联系方式/手机号格式/隐私勾选）→ 服务端强校验 → 成功后关闭卡片、刷新 state、弹 CSAT；错误内联展示
- 结束：POST /end → 显示已结束条与“开始新对话”；仍按 actions 弹 CSAT/留资（便于结束前没留资/没评价的顾客补交）
- 隐私声明：原生 modal，支持 Esc/点击遮罩关闭
- localStorage 保存会话 id，刷新可恢复；切换渠道自动新建，toast 提示

### 10.2 坐席工作台

- 三栏栅格（306px | 1fr | 348px；≤1260px 收窄；≤1180px 变两栏+侧栏换行；≤900px 单栏）
- 列表轮询 4s；详情轮询 2.2s（序号去乱序响应）；meta 轮询 15s（模型徽标/AI 开关/通知模式）
- 回复框草稿保存：轮询重绘详情时不清空 textarea（仅切换会话时清空）
- “收录为知识”按钮由事件委托处理，取上方最近的 user 消息作为问题、被点击的回答为答案
- 粘贴建议：显示模式/未覆盖/建议转人工/来源，复制成功/失败 toast
- AI 开关：与看板一致；关闭时当前 bot 会话被转人工，界面由下一次详情轮询刷新

### 10.3 数据看板

- 纯 DOM 绘制柱状图/进度条（无图表库/CDN）；`height %`/`width %`
- 轮询 8s；切换范围只重取统计/线索/列表；线索表与最近对话在每次刷新中安全重建 DOM（所有动态文本用 textContent）
- 所有用户/AI 文本走 `escapeHtml`/`renderRich` 或 textContent，杜绝 XSS
- 空状态文案齐全（无会话/无线索/无未解决/无趋势）

### 10.4 抖音私信模拟器（`/douyin-sim`，v1.1 新增）

- 两栏布局（≤900px 单栏）：左侧仿抖音私信聊天卡（深色“抖”头像、模拟用户 ID/昵称可切换、快捷 chips、消息气泡、AI 推荐标注“含推荐方案”、人工顾问气泡、正在接待/已留资状态、出站状态）；右侧通道状态（模式、模拟器开关、Webhook 验签要求、live 就绪/缺失凭证、提示）、最近出站记录（模拟发送/已发送/失败+error）、真实接入步骤清单
- JS：初始化读取 localStorage 中的模拟用户（默认 `dy_new_001` / `抖音新客·小美`）；`POST /api/douyin/simulate` 发送；成功后用返回 state 渲染；2.5s 轮询 `/api/douyin/simulate/session` 获取坐席台人工回复；9s 轮询 `/api/douyin/status` 更新状态/outbox；发送中展示正在输入并禁用按钮
- 与客户对话页不同：无留资表单/CSAT 卡片（抖音渠道留资由文字自动识别 + 确认消息完成），没有外部链接/二维码；不调用真实抖音接口（simulator 模式），live 模式页面自动禁用
- 坐席台侧栏新增“抖音私信通道”卡片（`/api/douyin/status` 每 20s 刷新）+ 打开模拟器链接；顶栏导航在有/无新增入口同步
- 安全：文本全部 textContent / renderRich 安全渲染；状态卡仅显示布尔配置，不显示密钥；出站记录文本来自已清洗的 outbox

---

## 11. 安全与隐私实现清单

- `.env` 不进版本库（`.gitignore`）；`.env.example` 不含真实密钥；日志不打印 Key/Token；`/api/meta` 不返回 Key
- 默认绑定 `127.0.0.1`；v1.3 提供 admin/agent 登录、服务端可吊销会话、PBKDF2 密码哈希、登录/登出审计、签名会话 Cookie、CSRF、Origin 检查、进程内限流；公网部署仍必须加 HTTPS/WAF、强随机 `AUTH_SECRET`、替换示例密码，并注意会话/限流是单实例内存态
- 输入长度/类型校验；静态路径限定；请求体 64KB；CSP 禁外部脚本
- SQL 全部参数化（无字符串拼接用户输入）；输出前 JSON 序列化默认转义
- 模型侧：不把留资表单/确认消息发进模型；对话历史的手机号/身份证/微信号先脱敏；系统提示词不暴露给前端；内部标记解析后剥离
- 抖音 Webhook：`X-Douyin-Signature = sha1(client_secret + rawBody)` 验签，**simulator/live 都强制配置 secret**，缺失/错误签名 401；原始请求体上限 256KB；challenge 在 `DOUYIN_CHALLENGE_TTL_SECONDS` 内防重放；`server_message_id` 去重；异步处理失败退避重试；出站前结构化清洗链接/二维码/扫码/加我/微信/vx/V信/wx 并保留脱敏掩码，超 1000 字按句边界截断；`/api/douyin/status` 只返回布尔配置/缺失项；`live` 默认关闭模拟器；`channel_events.payload` 落库前脱敏并按 `CHANNEL_EVENT_TTL_DAYS` 清理
- 数据访问：管理页面与 API 按 admin/agent 鉴权（agent 不可看板/导出/删除/重载/改设置）；管理员线索列表只返回脱敏联系方式；`GET /api/data/export` 与 `DELETE /api/conversations/{id}` 仅 admin；客户公开对话接口仍为匿名入口，依赖会话 ID、SameSite/Origin 与限流
- 演示数据：手机号、姓名、地址、人物、价格均为虚构；`data/` 可随时删除重置
- 外部链接：无；所有资源本地

---

## 12. 运行与测试

### 12.1 运行

```powershell
cd yueyan-ai-customer-service
python server.py            # 默认 127.0.0.1:8000
# 或
python server.py --port 8010
python server.py --demo     # 强制不调用 DeepSeek
```

- 访问：`http://127.0.0.1:8000/`、`/douyin-sim`、`/agent`、`/dashboard`
- 首次启动自动创建 `data/app.db`、`data/server.log`、`data/notify.log`
- 重置演示数据：停止服务 → 删除 `data/app.db*`、`data/notify.log` → 重新启动（knowledge 不动）
- 运行 `python scripts/seed_demo.py --reset` 后，`data/app.db` 含 5 个可复现演示会话（端到端走查 3 个 + 需求推荐演示 1 个 + 抖音模拟器新客 1 个，见需求文档 FR-09 / FR-10）
- 抖音通道默认 `DOUYIN_MODE=simulator`（`.env`）；真实 live 所需四个凭证与公网 HTTPS 回调见需求文档 3.1 与 README

### 12.2 自动化测试结果（2026-12-28）

| 测试 | 方式 | 结果 |
|---|---|---|
| 单元测试（v1.3） | `python -m unittest discover -s tests -p "test_*.py"` | **81 项全部通过**：41 项核心业务 + 40 项安全/可靠性回归（登录/角色/CSRF/登出、服务端会话吊销与改密失效、PBKDF2 与弱配置拒绝启动、公开接口脱敏与坐席接口鉴权、登录/登出审计、导出/删除二次确认、通知默认脱敏、否定词对抗、限流/锁有界、并发接管抑制过期 AI 回复、抖音强制验签/challenge 防重放/出站清洗/句边界截断、Webhook 缺签名 401 等） |
| HTTP API 冒烟 | 对运行中服务逐接口 urllib 调用（真实 DeepSeek） | 通过：meta/建会话/问价回复+弹留资/未勾隐私拒绝/留资/CSAT/人工模式不自动回/结束 409/投诉转人工/未接管禁止回复/接管/回复/客户可见/释放/关闭/建议回复/测试通知/看板/线索/会话列表 |
| 真实 DeepSeek 问答 | 原有 7 类基础问题 + 新增 5 类需求推荐问题 | 基础问答 0.8–1.4 秒/条（小气泡价格、光子嫩肤合规、敏感肌、砍价、带宠物兜底、周三预约、AI 身份）；需求推荐 1.4–2.2 秒/条：**“想了解一下项目，最近脸很干”→ 干燥缺水方案 + 深层水润修护 ¥358 + 水光焕亮补水 ¥238**；熬夜暗沉→嫩肤焕亮+水光；肩颈酸想放松→肩颈疲劳优先（肩颈+头部+面部拨筋）；第一次来→新客体验套餐 ¥99+小气泡+水光；T区出油黑头+脸干→小气泡+水光 |
| 浏览器端到端 | `node tests/browser_e2e.mjs`（CDP 驱动真实 Chrome，无第三方依赖） | 通过：微信私信问价→留资（李女士 13912345678 小气泡清洁）→CSAT 5 星→坐席台回复→客户页轮询收到人工回复→美团渠道粘贴消息生成建议（含 128）→收录知识弹窗→AI 开关关/开→抖音私信 光子嫩肤/敏感肌 298→美团咨询投诉硬转人工→看板 KPI/线索/最近对话；**浏览器控制台错误 0** |
| 推荐卡片 UI 走查 | `node tests/reco_ui_test.mjs`（CDP 真实 Chrome） | 通过：自动新建会话 → 发送“想了解一下项目，最近脸很干”→ 出现结构化的“为你推荐”卡片（方案名“先集中补水，再做日常保湿维稳”、需求标签“干燥缺水”、3 步方案、深层水润修护护理 ¥358/约60分钟 + 水光焕亮补水护理 ¥238/约50分钟、CTA）；回复不再是旧兜底；纯需求不自动弹表单；点击 CTA 打开留资卡且意向项目自动预选“深层水润修护护理”；**浏览器控制台错误 0**；截图 `customer-rec-1..4-*.png` |
| 抖音模拟器 UI 走查 | `node tests/douyin_ui_test.mjs`（CDP 真实 Chrome，连接真实运行的 DeepSeek 服务） | 通过：/douyin-sim 模式显示模拟器；新客“想了解一下项目，最近脸很干”→ 自报 AI + 推荐深层水润 ¥358/水光焕亮 ¥238 + 新客套餐，不出现兜底、不问微信号，outbox 模拟发送；“抖音团购券能用吗”→ 不编造、以门店抖音主页/来客页面为准；留手机号 13800138000 约周三小气泡 → 自动建线索（项目小气泡清洁/渠道抖音私信/脱敏 138****8000 确认）→ 转人工 → 坐席台看到抖音会话、人工回复 → 模拟器轮询收到人工回复；**0 控制台错误**；截图 douyin-1..4 / agent-douyin.png |
| 视觉走查 | Chrome 无头截图 + 人工审阅 1440×1050 / 1600×1050 / 1440×1300 / 1440×1160 | 四端（含抖音模拟器）布局/字体/对比/中文换行/空状态/图表正常；推荐卡完整可滚动、留资卡不再被输入栏遮挡；抖音模拟器状态卡/出站记录/对话清晰；截图见 `docs/screenshots/` |

**未覆盖/需注意**：外部通知通道仅验证了“未配置走日志”的路径与代码分支，未用真实企业微信/PushPlus/ServerKey 账号做线上联调；未做高并发、长时间稳定性、渗透测试；**抖音未做真实 live 联调（无企业号/开放平台凭证与公网 HTTPS 回调）**，live 发送链路仅 mock HTTP 单测，真实协议字段以上线前开放平台文档/沙箱为准；微信、美团渠道对接属于 v2。

### 12.3 演示数据（`python scripts/seed_demo.py --reset` 后）

| 会话 | 渠道 | 状态 | 内容 |
|---|---|---|---|
| c_ab8ce580 | 微信私信 | human（已留资，人工已回复） | 李女士：小气泡多少钱 → AI 回复 ¥128/¥99 → 留资（13912345678，小气泡清洁，12:00–18:00，已同意隐私声明）→ CSAT 5 星 → 顾问小雅人工回复 |
| c_0799580a | 抖音私信 | bot | “你们有光子嫩肤吗？”→ 明确不开展并引导正规医疗机构；“敏感肌修护多少钱？”→ ¥298 |
| c_8944e04f | 美团咨询 | human（待接待） | “我要投诉你们服务态度太差，我要退款”→ 规则硬转人工 + 留资卡未提交；未解决问题记录 |
| c_f944f184 | 微信私信 | bot | “想了解一下项目，最近脸很干”→ 需求识别为干燥缺水 → AI 回复推荐方案（3 步）+ 2 个推荐项目 → 前端展示“为你推荐”卡片（深层水润修护护理 ¥358/约 60 分钟、水光焕亮补水护理 ¥238/约 50 分钟）+ 注意事项 + 追问 + “预约 / 留资”CTA（自动预选首个推荐项目） |
| c_4e5858a3 | 抖音私信（真实通道适配器 simulator） | human（已留资，人工已回复） | 模拟新客“抖音新客·小美”（open_id=dy_new_001）→ “想了解一下项目，最近脸很干”→ 自报 AI + 3 步方案 + 深层水润 ¥358/水光焕亮 ¥238 + 新客 ¥99 → “抖音团购券能用吗？”→ 不编造团购价/以门店抖音主页为准 + 请留手机号 → “我手机号 13800138000，想约周三下午做小气泡”→ AI 回复 + 自动留资（线索 #3，手机号，项目小气泡清洁，渠道抖音私信，自动识别）+ 脱敏确认（138****8000）+ 转人工（高意向留资）+ 通知日志 → 坐席台人工回复（模拟发送 outbox）→ 模拟器轮询收到；channel_events 3 条 processed、outbox 5 条 simulated |

看板（今日）：会话 5、消息 24、留资 2（有效 2）、留资率 40.0%、平均轮数 1.6、CSAT 5.0（1 份）、转人工率 60.0%（3 个会话）、Top 未解决 1 条（投诉）、热门项目 小气泡清洁（2）/深层水润修护护理（1）/敏感肌舒缓修护（1）、转人工原因 高意向留资（2）/投诉退款纠纷（1）。

---

## 13. 架构决策记录（ADR 摘要）

| 决策 | 选择 | 理由 / 代价 |
|---|---|---|
| 后端技术 | Python 3.11 标准库，单进程 | 零依赖、一条命令、预算最低；并发与扩展性有限（单机演示足够），v2 可迁 FastAPI/Node |
| 存储 | SQLite（WAL） | 零运维、单文件易备份；多店/高并发需迁服务型数据库 |
| 前端 | 原生 HTML/CSS/JS，三页面 | 无构建、无 CDN、离线可用、加载快；组件复用靠 common.js |
| 检索 | 字符二元组 BM25 + 项目别名 + 意图拼接 | 零依赖、可解释、够用；对同义改写和超大规模知识有限，v2 上向量+重排 |
| 需求推荐 | 关键词/否定/语境规则映射 + 结构化推荐 JSON + 推荐卡 + LLM 自然改写 | 不依赖模型“猜需求”，稳定覆盖常见表达、可解释可单测；“想了解/脸干”不再落入兜底；确定性文案兜底防止模型漏推荐；新增表达需补充关键词或知识，可维护 |
| 抖音接入 | 官方 Webhook（验签+challenge）+ `/im/send/msg/` 场景一回复；默认 simulator 走同一通道代码；live 需企业号授权、`im.direct_message`、公网 HTTPS、OAuth 凭证 | 只走官方能力不碰外挂；本地可完整验收，不伪造“已连上真实抖音”；真实字段/审核以开放平台为准，上线前需 live 联调 |
| 抖音场景适配 | 渠道 Prompt + `knowledge/douyin.md` + 出站清洗兜底 + 文字自动留资 | 新客优先 ¥99/简短口语化/团购不编造/不发链接二维码微信号；自动识别顾客主动留的手机号→线索+转人工+通知；出站清洗做最后防线 |
| 模型调用 | DeepSeek OpenAI 兼容 `/chat/completions`，服务端流式聚合 | 成本极低、响应快（约 1s）、中文好；外部可用性依赖已做降级 |
| 生成结果展示 | 整段校验后再返回前端 | 防止未经校验的金额/承诺展示给顾客；牺牲逐字流式体验，用输入动画弥补 |
| 模型控制 | 纯文本输出 + 内部标记 `[[UNSURE/LEAD_FORM/HUMAN]]` | 比 function calling 更简单、跨模型、易调试；需处理模型不输出标记时的兜底（规则自动弹留资/连续未解决），标记绝不展示 |
| 硬触发 | 规则前置，不调用模型 | 100% 拦截投诉/退款/医学/人工请求，零延迟、零成本、可预期；规则需持续维护词表 |
| 降级 | 本地知识库演示回复 | 无 Key/失败时仍能完整演示业务流；不试图模仿模型文采 |
| 通知 | 可配置多通道 + 日志兜底 + 异步 | 免费/低成本、适合县城小店；失败不影响对话 |
| AI 开关 | 全局设置，关闭时把现有 bot 会话一并转人工 | 符合“老板随时能关、切回人工”的直觉；再开启只影响新会话，避免误把已人工会话交回 AI |
| 知识回流 | 写待审核 Markdown，不自动生效 | 防止错误/不满意回答直接污染知识库；人工审核成本可控 |
| 鉴权与 Webhook 边界 | v1.3 引入 admin/agent 登录 + 服务端可吊销会话 + PBKDF2 + 登录/登出审计 + 签名 Cookie/CSRF/Origin/限流；管理端与 Webhook 分离：管理端走会话，Webhook 不要求 Cookie 但强制验签 | 不引入第三方依赖，适合单店/小团队；Webhook 是机器到机器入口，不能复用浏览器会话；simulator 页面用独立 `/api/douyin/simulate`，避免为了本地演示放宽公网 Webhook 验签 |

---

## 14. 代码阅读顺序建议

1. `docs/requirements.md`（为什么做/做什么，含 FR-02A 需求推荐）
2. `app/config.py`、`app/utils.py`（配置与时间）
3. `app/knowledge.py`（知识库与检索）
4. `app/recommend.py` + `knowledge/recommendations.json`（需求识别与推荐）
5. `app/guardrails.py`（红线与校验）
6. `app/chat.py`（主流程，从 `handle_message` 读起）
7. `app/douyin.py` + `knowledge/douyin.md`（抖音通道适配与场景口径）
8. `app/store.py`、`app/db.py`（数据，含 channel_sessions/events/outbox）
9. `app/api.py`、`server.py`（接口与启动，含 Webhook 原始体验签）
10. `static/index.html` + `assets/chat.js`（客户体验，含推荐卡）
11. `static/douyin.html` + `assets/douyin.js`（抖音私信模拟器）
12. `static/agent.html` + `assets/agent.js`（坐席体验）
13. `static/dashboard.html` + `assets/dashboard.js`（运营视角）
