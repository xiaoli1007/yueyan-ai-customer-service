# 部署到 Hugging Face Spaces（0 成本在线 Demo）

> 目标：得到一个**可公开访问的链接**，别人点开就能试用本项目的演示页面。
> 该部署默认使用**演示模式**：不调用 DeepSeek、不启用登录，每次启动重灌演示数据，因此 **0 模型费用**。

## 1. 准备

- 一个 Hugging Face 账号（免费）。
- 本仓库已包含所需 `Dockerfile`：它监听 `0.0.0.0:$PORT`，启动时执行 `seed_demo.py --reset` 再起服务。

## 2. 创建 Space

1. 登录 https://huggingface.co/spaces
2. 点右上角 **New Space**。
3. 填：
   - **Space name**：例如 `yueyan-ai-demo`
   - **License**：MIT（可选）
   - **SDK**：选 **Docker**（不是 Gradio/Streamlit）
   - **Docker template**：**Blank**
   - 仓库可见性：Public（要发给别人试用就选 Public）
4. 创建后进入该 Space 的 **Files** 页面。

## 3. 把本项目推上去

有两种方式，推荐第一种：

### 方式 A：直接关联本仓库

如果本仓库已公开，可以在 Space 设置里把 Space 仓库指到它；更简单的是手动推送文件：

```powershell
git clone https://huggingface.co/spaces/<你的用户名>/<space名>
cd <space名>
# 把本项目文件（app/ static/ knowledge/ server.py scripts/seed_demo.py Dockerfile .dockerignore）复制进来
git add .
git commit -m "deploy yueyan-ai demo"
git push
```

> 只需要演示运行所需文件：`app/`、`static/`、`knowledge/`、`server.py`、`scripts/seed_demo.py`、`Dockerfile`、`.dockerignore`。`docs/`、`eval/`、`tests/`、`research/` 可以不推（`Dockerfile` 里也没 COPY 它们）。

### 方式 B：在本仓库内用 HF CLI 推（需要先装 huggingface_hub）

```powershell
pip install huggingface_hub
huggingface-cli login
huggingface-cli repo create yueyan-ai-demo --type=space --sdk=docker
git clone https://huggingface.co/spaces/<你的用户名>/yueyan-ai-demo
# 复制本仓库文件进去，提交推送
```

## 4. 环境变量（默认即可，无需改）

`Dockerfile` 已内置以下安全默认值：

```text
DEMO_MODE=1
AUTH_ENABLED=0
DOUYIN_MODE=simulator
DOUYIN_SIMULATOR_ENABLED=1
SEED_DEMO_ON_START=1
```

Hugging Face 会自动注入 `PORT=7860`；`server.py` 读取该变量并监听对应端口，无需手工配置。

## 5. 打开 Demo

Space 构建完成后，链接形如：

```text
https://huggingface.co/spaces/<你的用户名>/yueyan-ai-demo
```

在 Space 页面右上角或 **Settings → Embed this Space** 可拿到直接可访问的 `/` 地址。

## 6. 注意事项

- **冷启动**：免费 Space 闲置后会休眠，下次访问要等几十秒启动（启动时会重灌演示数据）。
- **数据是模拟的**：品牌/门店/价格/会话均为演示数据，不是真实门店。
- **演示模式不调 DeepSeek**：回复来自本地知识库，页面与流程可完整点击，但不是真实 LLM 回答。
- **免费档资源有限**：适合“看一看、点一点”，不适合多人并发或生产。
- 若要真实 AI 回复，需要把 `DEMO_MODE` 改为 0 并提供 DeepSeek Key（Secret），会开始产生 token 费用；且不建议在公开 Demo 里裸放 Key，需加后端代理与限流。
