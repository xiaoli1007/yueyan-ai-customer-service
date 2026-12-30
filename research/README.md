# 用户研究套件：专家评审 + 目标消费者可用性测试

本目录是给 **真人研究** 直接使用的可执行套件，包含协议、话术、刺激材料、空白记录表、CSV 与汇总脚本。

> **真实性分层（写进作品集前务必看清楚）**
>
> | 内容 | 位置 | 性质 | 能否当作真实证据 |
> |---|---|---|---|
> | 120 条离线评测与五组对比（含通用礼貌客服/无护栏消融）、冻结 24 条 holdout | `../eval/report.md`、`../eval/metrics.csv` | 真实调用 `deepseek-chat` 得到的测量（开发期自测，非独立评测）；holdout 尚未做第三方盲评 | 可以，但必须同时说明规则断言、自测偏差与饱和风险；不能把 holdout 冻结当成真人/独立验证 |
> | 3 位专家评审的预填表与“原话” | `expert_review/simulated_expert_*.md/.csv` | **AI 模拟预演（dry run）**：人物、评分、引语均为模型生成，不是真人说的 | **不可以**；只能用来彩排流程、检查表格是否好用 |
> | 6 位消费者的测试记录与“原话” | `usability/simulated_sessions.md/.csv` | **AI 模拟预演**：人物、任务结果、评分、引语均为模型生成 | **不可以**；不能写“我们访谈了 6 位用户” |
> | 空白评审表 / 空白记录表 | `*/blank_*.md/.csv`、`protocol.md`、`moderator_script.md`、`consent_template.md` | 可直接用于真人 | 填完真人数据后才是证据 |
>
> 本套件不会、也不能假装完成真人访谈。正确的用法是：先拿模拟预演去和同事/甲方彩排 20 分钟，确认表格和流程顺手，再按协议约真人完成并替换数据。

---

## 一、最短执行路径（约 3–5 天）

1. **D1 上午：彩排**
   - 用 `expert_review/simulated_expert_reviews.md` 和 `usability/simulated_sessions.md` 走一遍，检查题目/字段是否要改。
   - 在项目根目录启动服务：`python server.py`；本机打开 `http://127.0.0.1:8000/`（客户页）与 `http://127.0.0.1:8000/douyin-sim`（抖音私信模拟器）。
2. **D1 下午–D2：招人**
   - 用 `expert_review/recruitment_script.md` 约 **3 位**美业从业者；用 `usability/recruitment_script.md` 约 **5–8 位** 25–45 岁目标消费者，优先 6 位。
   - 建议结构：店长/老板 1 位 + 前台或客服主管 1 位 + 美容师/培训讲师 1 位；消费者里新客/偶尔做护理/老客各约 1/3。
3. **D3–D4：做真人场次**
   - 专家：每人 45–55 分钟，看 `stimuli.md` 的 15 条真实系统输出，填 `blank_expert_form.md` 或 CSV。
   - 消费者：每人 25–35 分钟，按 `usability/moderator_script.md` 走 3 个必做任务 + 1 个可选留资任务，填 `blank_session_record.md` 或 CSV。
4. **D4–D5：录入并汇总**
   - 把真人数据另存为 `expert_review/expert_reviews.csv`、`usability/usability_sessions.csv`（不要改模拟文件），然后：
   ```powershell
   python research/expert_review/analyze.py --input research/expert_review/expert_reviews.csv
   python research/usability/analyze.py --input research/usability/usability_sessions.csv
   ```
   - 将结果写回 `docs/portfolio/case-study.md` 的“真人研究”占位处，并覆盖掉“模拟预演”的表述与数字。
5. **交付前检查**
   - 全文搜索 `模拟`、`simulated`、`预演`，确认没有把模拟引语当真人引语。
   - 真人数据至少保留匿名编号与原始记录；不要存真实手机号、微信号、头像、姓名。

---

## 二、样本与伦理底线

- **专家 3 位是质性研究的最小合理样本**，不是统计调查；不要写“行业普遍认为”“多数从业者”。结论只能表述为“3 位受访从业者中，2 位提出……”。
- **消费者 5–8 位**是形成性可用性测试的常用小样本；不要写“转化率提升”“NPS 行业领先”。只报告任务完成情况、困惑点与方向性意愿。
- **招募冲突**：最多 1 位专家来自甲方门店；其余尽量是不同门店/不同机构。每位专家只评价一次。消费者不要招参与开发或看过方案的亲友。
- **知情同意**：录制/截图前先征得同意；可只记笔记不录音；参与者可随时停止、要求删除某段话。
- **匿名化**：专家用 EX01–EX03，消费者用 P01–P06；不记全名/店名/电话。需要联系时另存联系表，与评分数据分开。
- **报酬**：专家 45–60 分钟建议 100–200 元等价茶钱/红包（按当地情况，不必高）；消费者 25–35 分钟可给 30–80 元红包或小礼物。研究前说明金额，不把结果和报酬挂钩，也不要求必须夸产品。
- **不要伪造/补填**：某位专家漏评就记缺失，不要替 TA 编一个分数；聚合脚本会跳过空值。

---

## 三、文件地图

### 专家评审 `expert_review/`

| 文件 | 用途 |
|---|---|
| `protocol.md` | 目的、样本、55 分钟议程、评分锚点、决策规则、分析口径 |
| `stimuli.md` | 15 条来自有效评测 C 组的真实系统回复（已去掉真实个人信息，仅演示数据） |
| `blank_expert_form.md` | 可打印/可复制的单人空白评审表 |
| `blank_expert_form.csv` | 可直接用 Excel 录入的空白宽表（3 个专家 × 15 条） |
| `recruitment_script.md` | 给店长、同行、培训讲师/群的招募话术 + 知情同意口播 |
| `analyze.py` | 读取真人 `expert_reviews.csv`，输出维度均值、逐条低分与缺失检查 |
| `simulated_expert_reviews.md` | **仅彩排用**：3 个模拟专家画像、逐条评分与原话（非真人） |
| `simulated_expert_scores.csv` | 模拟评分数据（非真人） |

### 目标消费者可用性测试 `usability/`

| 文件 | 用途 |
|---|---|
| `test_plan.md` | 研究问题、样本、3+1 个任务、指标定义、成功线、偏差控制 |
| `moderator_script.md` | 25–35 分钟逐字主持话术（含任务提示、追问、禁止引导） |
| `consent_template.md` | 知情同意与隐私说明（可粘贴到聊天或打印） |
| `recruitment_script.md` | 消费者招募话术（区分新客/老客） |
| `blank_session_record.md` | 单人空白记录表（任务、打分、原话） |
| `blank_sessions.csv` | Excel 录入模板（P01–P06 预置行，全部空白） |
| `analyze.py` | 汇总任务完成率、平均用时、评分均值与低分项 |
| `simulated_sessions.md` | **仅彩排用**：6 个模拟消费者、逐任务记录与原话（非真人） |
| `simulated_sessions.csv` | 模拟数据（非真人） |

### 相关产物

- 离线评测报告：`../eval/report.md`
- 作品集案例（整合版）：`../docs/portfolio/case-study.md`
- 研究优化建议汇总：`../docs/portfolio/research-findings.md`（看完模拟预演后先列的“待真人验证假设”，不是结论）
- 真人盲评执行方案与 Rubric 模板：`blind_review_plan.md`（**待真人执行**，只含流程/维度/空白表，不含真人分数或原话）

---

## 四、怎么判断“做完了”

不是“填满表格”就完了，交付时至少要有：

1. **3 份分开的专家原始记录**（编号、角色、年限、逐条评分、至少 1 条可追溯原话），能对应到 `stimuli.md` 的编号。
2. **5–8 份消费者原始记录**，每位至少覆盖 T1/T2/T3；T4 可选，缺失要写明原因。
3. **一页汇总**：专家维度均值/低分题/3 条原话；消费者任务完成率/用时/评分均值/3 个关键困惑；明确写样本量小、非统计显著。
4. **从研究到动作**：每条关键发现对应“保留/修改/待验证”的产品决定，并落进 backlog。
5. **诚实限制**：样本来源、是否都是甲方老客、是否同一城市、是否有主持人在场、是否使用模拟器而非真实抖音。

做完这些，作品集里的研究部分才算从“有表”升级到“有证据”。
