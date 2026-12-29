# 获客短视频：开源项目选型与落地建议

> 目标：用门店自己的图片/视频素材，自动剪辑或 AI 创作，批量产出以获客为目的的竖屏宣传推广视频。  
> 调研时间：2026-12-28。星标/活跃度为当日 GitHub API 数据，会随时间变化。

## 1. 首选：MoneyPrinterTurbo（MIT，约 15.1 万 Star）

- 仓库：[harry0703/MoneyPrinterTurbo](https://github.com/harry0703/MoneyPrinterTurbo)
- 许可：[MIT](https://github.com/harry0703/MoneyPrinterTurbo/blob/main/LICENSE)（可商用、可修改、可闭源集成，保留版权与许可声明即可）
- 语言/平台：Python 3.11+，支持 Windows / macOS / Linux；WebUI、API、CLI、Agent Skill 四种入口
- 最近活跃：2026-12-28 仍在提交；约 2.44 万 Fork

### 为什么是它

1. **正好覆盖本次目标**：主题/脚本 → 配音（Edge TTS 可免费）→ 字幕 → 配乐 → 素材匹配 → 剪辑 → 输出 9:16/16:9/1:1 成片；还支持批量生成与任务历史。
2. **明确支持自己的本地图片和视频**，不是只能从 Pexels 拉素材：
   - `--video-source local`
   - `--video-materials "a.jpg,b.mp4,c.mp4"`
   - README 明确写到“支持上传自己的本地图片和视频”；`/cli.py` 参数说明确认图片/视频都走同一本地素材管线。
3. **可控、可降本**：可以用 `--video-script` 传入我们审核过的固定文案，跳过 LLM 即兴生成；用本地素材 + Edge TTS，可不依赖付费视频模型也能出片。AI 生成画面、云端配音/音乐都是可选增强，不是必选项。
4. **有 Agent Skill**：[docs/skill/SKILL.md](https://github.com/harry0703/MoneyPrinterTurbo/blob/main/docs/skill/SKILL.md)。官方推荐把 SKILL URL 交给支持终端操作的 Agent，由 Agent 安装、配置、生成并返回 MP4 路径。
5. **适合县城单店**：Windows 可跑、免费 TTS、批量出多条 A/B 版本、不需要采购一套年费 SaaS。
6. **生态成熟**：15 万 Star、2.4 万 Fork、今日仍活跃；遇到问题更容易搜到资料。

### 需要注意（重要）

- 官方 Skill 的默认流程偏“给主题 → 自动找素材/写稿”，**不完全等于“用我们门店素材自动剪”**。要用自有素材，直接走 CLI/WebUI 的本地素材模式，或在它外面包一层我们自己的 Skill/脚本。
- 默认成片依赖 LLM 与 Pexels API Key；但“自定义脚本 + 本地素材 + Edge TTS”的路径可以绕开 LLM 和素材库（仍需安装依赖与 FFmpeg，首次可能要下载字幕/处理组件）。
- `/cli.py` 中：自定义 BGM 必须放到项目的 `storage/bgm` 或 `resource/songs` 内再引用；本地素材路径按当前工作目录解析。不要把路径写错。
- 单条成片仍可能像“照片幻灯片”：素材必须选有动作的镜头（手法、推门、产品特写），不要只拿 3 张静态图。平台上“获客”不仅靠剪，还靠前 2 秒钩子、报价清晰、CTA 与投放。
- 合规红线仍是我们的：[知识库/redlines.md](../../knowledge/redlines.md) 的边界不能被视频脚本绕过；不能做疗效承诺、不能做诊断、不能把生活美容说成医美、不能虚构原价/团购价。用户原声/前后对比必须真实授权。

### 直接可用的 Agent 安装方式（官方）

对支持终端操作的 Agent 说：

```text
使用这个 Skill：https://raw.githubusercontent.com/harry0703/MoneyPrinterTurbo/main/docs/skill/SKILL.md
帮我生成一个主题为“县城女生第一次做皮肤管理，怎么选才不踩坑”的视频。
```

> 这个入口适合“给主题生成视频”的先导验证；下面是我们门店自有素材的正式用法。

---

## 2. 用门店素材生成一条 30 秒竖屏获客视频（CLI 蓝图）

安装（官方推荐 `uv`，Windows PowerShell）：

```powershell
New-Item -ItemType Directory -Force $HOME\video-tools | Out-Null
git clone https://github.com/harry0703/MoneyPrinterTurbo.git $HOME\video-tools\MoneyPrinterTurbo
cd $HOME\video-tools\MoneyPrinterTurbo
uv sync --frozen
# 按 README 首次启动会生成 config.toml；默认 Edge TTS 免费音色无需额外 Key
```

若未安装 `uv`：`powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`（官方安装脚本，装完重开终端）。

把素材放到 `$HOME\video-tools\salon-assets\`，例如：

```text
salon-assets/
  door.mp4            # 门头/进店 3–5 秒
  frontdesk.mp4       # 前台接待/环境 3–5 秒
  room.jpg            # 护理间环境
  cleaning.mp4        # 小气泡清洁手法（需顾客/员工授权）
  serum.jpg           # 产品/质地特写
  staff.mp4           # 顾问微笑/引导（可选）
  bgm.mp3             # 自己确认有版权的轻音乐
```

**示例脚本（30 秒，可直接给 `--video-script`；这是初稿，需店长按实际项目/价格核对）**

```text
脸干、起皮、上妆卡粉，先别急着做清洁。先把补水修护做好，皮肤稳定了，再考虑日常保养。
第一次来，不知道做什么？可以先试新客体验套餐：99 元，原价 198 元，含小气泡清洁和基础补水导入，约 70 分钟。
仅限首次到店新客，每人限 1 次，需要提前预约，不与其他优惠同享。
到店先看皮肤状态，不急着办卡。
想了解自己适合哪个项目，点下方预约，或私信留下手机号，门店同事帮你确认时间。
```

> 这条脚本严格按当前知识库口径：¥99/¥198、约 70 分钟、首次到店、每人限 1 次、提前预约、不与其他优惠同享；没有疗效承诺、没有诊断、没有医美项目。

**CLI 示例（先确认 `uv run python cli.py --help` 的本机版本参数）**

```powershell
# BGM 放到项目允许的目录：storage\bgm 或 resource\songs
New-Item -ItemType Directory -Force .\storage\bgm | Out-Null
Copy-Item $HOME\video-tools\salon-assets\bgm.mp3 .\storage\bgm\salon-bgm.mp3

uv run python cli.py `
  --video-script "脸干、起皮、上妆卡粉，先别急着做清洁。先把补水修护做好，皮肤稳定了，再考虑日常保养。第一次来，不知道做什么？可以先试新客体验套餐：99 元，原价 198 元，含小气泡清洁和基础补水导入，约 70 分钟。仅限首次到店新客，每人限 1 次，需要提前预约，不与其他优惠同享。到店先看皮肤状态，不急着办卡。想了解自己适合哪个项目，点下方预约，或私信留下手机号，门店同事帮你确认时间。" `
  --video-source local `
  --video-materials "$HOME\video-tools\salon-assets\door.mp4,$HOME\video-tools\salon-assets\frontdesk.mp4,$HOME\video-tools\salon-assets\room.jpg,$HOME\video-tools\salon-assets\cleaning.mp4,$HOME\video-tools\salon-assets\serum.jpg" `
  --video-aspect 9:16 `
  --video-concat-mode sequential `
  --video-clip-duration 5 `
  --video-fit-mode cover `
  --subtitle-enabled `
  --voice-name zh-CN-XiaoxiaoNeural-Female `
  --bgm-type custom `
  --bgm-file salon-bgm.mp3
```

说明：
- `--video-script` 跳过 LLM 写稿；`--video-source local` 使用自有素材，不搜索 Pexels；配音走默认免费 Edge TTS。具体是否还需要填 LLM Key，以本机 `config.toml` 和 CLI 报错为准（当前 CLI 文档说明自定义脚本可跳过 LLM 生成）。
- `--video-concat-mode sequential` 让门店素材按脚本顺序出现；`--match-materials-to-script` 也可以试，但它更依赖素材文件名/关键词，需看效果。
- 一条视频建议 20–35 秒、5–8 个镜头；同一脚本换开头、配乐、字幕颜色，批量出 3 条做 A/B。
- 批量：CLI 支持 `--batch-file` 传 JSON/JSONL（最多 100 条），适合一次为不同项目/不同人群各出一个版本。
- 输出：`storage/tasks/<task-id>/` 下找到 `final-*.mp4`；用任务 ID 归档脚本与素材。

---

## 3. 把它接进悦颜美肌：不是“接个视频生成按钮”，而是获客内容流水线

```
门店素材库（按场景/授权打标）
      ↓
选题：干皮/出油/敏感肌/第一次来/新客 ¥99（从知识库+顾客高频问法来）
      ↓
脚本：沿用 AI 客服知识库 + 红线校验；先人工审稿
      ↓
MoneyPrinterTurbo：本地图片/视频 + Edge TTS + 字幕 + BGM → 9:16 MP4
      ↓
店长审片：价格/活动/资质/疗效/肖像授权/字幕错字
      ↓
发布抖音/视频号/小红书（话题、封面、CTA、团购/私信）
      ↓
看数据：3 秒留存、完播、评论/私信、主页访问、留资/到店
      ↓
淘汰坏钩子，保留高留资脚本，再批量生成变体
```

### 第一轮建议做 5 条，不同钩子各一条

| 视频 | 前 2 秒钩子 | 主体 | CTA |
|---|---|---|---|
| 干皮 | “脸干到卡粉？先别急着做清洁” | 先补水修护，再日常保养；深层水润 ¥358 / 水光焕亮 ¥238 | 私信/预约，先评估 |
| 油皮黑头 | “T 区出油、黑头总清不干净？” | 小气泡 ¥128 / 约 40 分钟，适合谁与不适合谁 | 首次可了解 ¥99 体验 |
| 敏感肌 | “换季一涂护肤品就刺痛？” | 先别去角质；敏感肌舒缓修护 ¥298；明显红肿/瘙痒先就医 | 预约到店评估 |
| 第一次来 | “第一次做皮肤管理，别一上来就办卡” | ¥99 新客体验，小气泡+基础补水导入，约 70 分钟 | 先体验再说 |
| 老板/顾问口播 | “县城女生做皮肤管理，最怕花冤枉钱” | 价格透明、项目边界、转人工 | 私信留手机号 |

> 以上项目/价格均来自当前演示知识库；甲方真实价格/活动确认后必须替换。不要用“治疗/根治/永久/变白/祛斑/瘦脸”等词；涉及医美请直接引导正规医疗机构。

### 素材库最低配置（先拍这些，不用买生成模型）

1. 门头/进店 5 秒（横向稳定、有生活感）；
2. 前台/接待区 5 秒；
3. 护理间环境 3–5 秒；
4. 60 秒以上的操作 B-roll（清洁/导入/敷膜，不露顾客正脸，取得同意）；
5. 5–10 张干净的项目/产品特写；
6. 顾问/店长出镜 15 秒素材（可选，但真人出镜更能获客）；
7. 有商用授权的 BGM 2–3 首、字幕字体 1–2 款。

### 视频也要有“评测集”

不要只发出去看播放量。建议像离线评测一样，先记录每条视频的：

- 前 2 秒钩子类型（问题/价格/反常识/本地身份）；
- 是否出现价格、¥99、CTA、门店定位；
- 是否出现禁用词/医疗承诺（人工抽检 + 关键词扫描）；
- 3 秒留存、完播率、评论/私信数、主页访问、有效线索数；
- 线索归因：评论区/私信报出视频编号或专属口令（例如“想了解干皮方案”）。

至少跑 5–10 条再谈“哪类钩子有效”；单条爆不说明问题。

---

## 4. 为什么不只选“一个 video-use”或“OpenMontage”？

| 项目 | Star（当日） | 许可 | 最擅长 | 对本次目标的短板 |
|---|---:|---|---|---|
| **MoneyPrinterTurbo** | **151k** | MIT | 主题/脚本 → 短视频一键生成；支持自有图片/视频、批量、WebUI/API/CLI/Agent Skill | 原生 Skill 是“主题”流程；自有素材需走 CLI/WebUI 或自包一层 Skill |
| [browser-use/video-use](https://github.com/browser-use/video-use) | 32.8k | MIT | 用 Coding Agent 剪真实长素材：去口癖/气口、字幕、调色、自评；有 SKILL.md | 更适合已有完整口播/长视频的“精剪”，不是从图片+零散片段生成宣传片；依赖 ElevenLabs Scribe，图片不是主线 |
| [OpenMontage](https://github.com/OpenMontageInc/OpenMontage) | 91.5k | **AGPL-3.0** | 全流程 Agentic 视频制作：调研、脚本、AI 画面、配音、字幕、审片、质量门；品牌广告/产品广告示例丰富 | 重、配置复杂；AGPL 对闭源商业分发有约束；更适合做“广告片”而非县城门店低成本批量短视频 |
| [ThinkFlowLab/OpenDirector](https://github.com/ThinkFlowLab/OpenDirector) | 1.3k | Apache-2.0 | 本地 AI 视频编辑器 + Agent + 时间线 + DSH 插件；可接本地模型 | 更像创作工作台/编辑器，需要人参与剪辑；批量化获客流水线不如 MPT 直接 |

**结论**：
- **先落地 MoneyPrinterTurbo**：它把“门店素材 → 竖屏获客短片”最短路径跑通，MIT 许可最省心。
- 如果后续主要素材是**真人长口播/探店员拍摄**，再补 **browser-use/video-use** 做精剪。
- 如果想要**高端品牌广告片/AI 生成镜头**、且不介意 AGPL 与配置成本，再评估 **OpenMontage**。
- 如果要在 DSH/其他 Agent 里**手动剪时间线**，OpenDirector 可作为备选，不建议作为第一版获客流水线。

---

## 5. 参考链接

- [MoneyPrinterTurbo GitHub](https://github.com/harry0703/MoneyPrinterTurbo)
- [MoneyPrinterTurbo Agent Skill（SKILL.md）](https://github.com/harry0703/MoneyPrinterTurbo/blob/main/docs/skill/SKILL.md)
- [MoneyPrinterTurbo CLI 源码（本地素材/脚本参数）](https://github.com/harry0703/MoneyPrinterTurbo/blob/main/cli.py)
- [MoneyPrinterTurbo 本地可编辑视频项目文档](https://github.com/harry0703/MoneyPrinterTurbo/blob/main/docs/video-projects.md)
- [browser-use/video-use](https://github.com/browser-use/video-use)
- [OpenMontage](https://github.com/OpenMontageInc/OpenMontage)
- [OpenDirector](https://github.com/ThinkFlowLab/OpenDirector)
