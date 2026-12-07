# Paper Wiki · 前沿论文发现流与 Obsidian LLM Wiki 工作台

> 将每日 arXiv / HuggingFace / OpenAlex 前沿论文、沉浸式微精读发现流、双栏连续滚动 PDF 深度精读，与 **Obsidian LLM Wiki** 双链知识库打通的个人科研工作台。

---

## 核心特性

### 1. 沉浸式前沿论文发现流（Discovery Feed）
- **6 大专享频道**：`全部前沿` · `CCF-A & 顶会` · `大厂 & LLM` · `Agent 架构` · `安全攻防` · `开源代码`。
- **三层秒开缓存**：后端启动错峰预热 + 本地磁盘缓存 + 前端 `localStorage` SWR 秒开，并按频道独立记忆阅读进度。
- **高留存微精读卡片**：核心亮点 + 举个栗子 + 技术坐标 + `01 问题 / 02 方法三板斧 / 03 结论` + 可带走的启发 + 硬核锐评 + 官方 GitHub `Code` 直达。
- **零额度「黑话秒懂」**：点击论文关键词直接走 Wikipedia / DuckDuckGo 瞬时查词，不消耗任何大模型额度。
- **丝滑手势闭环**：右滑收藏至「想看书架」（零 LLM 消耗）、左滑降权减少同类推荐、停留 2 秒自动记已读防重复；支持批量上传本地 PDF 至书架。
- **三套主题 + 主题自适应 PNG 分享图**：`极简白` / `暗夜` / `黑金水墨`（宣纸毛玻璃 + 朱砂小印章）。

### 2. 双栏 PDF 深度精读（Reader）
- **0ms 零等待进入**：点「立即精读」直接先看原版连续滚动 PDF，后台同步完成深度解析并无感刷新。
- **费曼大白话精讲 + 划词悬浮贴纸**：拒绝生硬学术黑话，用生活比喻讲透论文核心机制；右侧精读区支持划词弹出贴纸，一键「秒懂这个词」或「送去追问」。
- **人机协同阅读**：PDF 连续滚动 + 目录跳转 + 一键「适宽」+ 底部无遮挡划词（解释 / 翻译 / 摘录）+ 一键「讲透本页」图表公式拆解。
- **个人批注与跨论文关联**：基于向量模型（Embedding）自动推荐历史相似论文，支持多篇论文结构化对比矩阵。

### 3. Obsidian LLM Wiki 知识库
- 遵循 **Karpathy LLM Wiki** 理念，精读与对比矩阵一键沉淀至独立 Obsidian Vault：
  - `00_Inbox/`：每日收录流水
  - `01_Papers/`：单篇精读笔记、原版 PDF 与图表素材
  - `02_Wiki/`：`_Index.md` 总索引、专题综述页、`Concepts/` 前置概念卡片、多篇对比矩阵与自动生成的 `科研知识地图.canvas`（自动 `[[双链]]` + Git 快照）
  - `03_Weekly/`：周报沉淀
- 工作台内置 **「今日回顾」** 卡片，每天推送 1 条历史精读核心启发，防止论文“收藏即吃灰”。

---

## 技术架构

- **前端**：React 18 + Vite 5 + Tailwind CSS 3 + PDF.js + Lucide Icons（`frontend-web/`）
- **后端**：Python 3.12 + FastAPI + Uvicorn + PyMuPDF（`backend/`）
- **存储**：SQLite WAL（书架 / 已读 / 推荐权重 / 批注 / 向量）+ Obsidian Markdown Vault
- **可靠性**：React 全局 `ErrorBoundary` + 后端 LLM 模型自动降级链 + `scripts/smoke_test.py` 自动化冒烟测试

---

## 详细配置指南

运行前只需要配置两个核心文件：**`.env`**（模型接口与运行参数）和 **`profile.yaml`**（你的个人研究视角与 Wiki 专题分类）。

### 1. 配置 `.env`（模型与服务参数）

复制模板文件 `.env.example` 为 `.env`：

```bash
cp .env.example .env
```

按需填写以下字段（支持所有 OpenAI 兼容接口，如 OpenAI 官方、DeepSeek、OpenRouter、硅基流动或自建中转）：

```env
# 必填：OpenAI 兼容接口地址与 API Key
OPENAI_BASE_URL=https://your-openai-compatible-endpoint/v1
OPENAI_API_KEY=sk-your-api-key

# 主模型（用于 PDF 深度精读、费曼比喻精讲与 Wiki 综合）
OPENAI_MODEL=gpt-4o

# 是否启用多模态看图（若主模型不支持视觉，如 deepseek-chat，请设为 false）
ENABLE_VISION=true

# 可选：单独指定看图模型（不填则默认复用 OPENAI_MODEL）
# VISION_MODEL=gpt-4o

# 可选：发现流快速模型（用于刷论文卡片批量生成，建议用轻量高速模型）
# FEED_MODEL=gpt-4o-mini

# 可选：向量检索模型（用于相似论文推荐与跨论文问答）
EMBEDDING_MODEL=qwen3-embedding-8b

# 可选：Obsidian Vault 路径（默认 ./vault，也可直接填你本地已有 Obsidian 仓库的绝对路径）
VAULT_PATH=./vault

# 本地 Web 服务端口
PORT=8765

# 可选：远程访问密码（配置后打开网页需输入口令；纯本地使用可留空）
# ACCESS_TOKEN=
```

### 2. 配置 `profile.yaml`（个人研究视角与知识库分类）

项目根目录下的 `profile.yaml` 决定了 **AI 如何为你筛选雷达论文、以什么视角拆解方法、以及自动归档到 Obsidian 的哪些专题页**。你可以直接修改为你自己的研究方向（如 CV、机器人、生物医药、金融量化等）：

```yaml
# 1. 个人研究视角（AI 会按这里的偏好来拆解创新点、实验与落地局限性）
reader_perspective: >
  科研与工程两者兼顾：既讲清楚核心创新点、架构/训练机制与实验严谨性，
  也评估真实生产环境的落地可行性、延迟/算力开销与开源复用价值。

# 2. 重点关注领域（用于发现流推荐加权与每日雷达筛选）
focus_domains:
  - "头部大厂前沿论文与技术报告（OpenAI / Anthropic Claude / DeepSeek / Google DeepMind / Qwen）"
  - "LLM 核心前沿（架构创新、推理/RL 后训练、长上下文、多模态、对齐）"
  - "LLM Agent 架构、规划、记忆、工具调用、Coding Agent 与多智能体"
  - "LLM 安全与 Agent 安全（MCP/工具投毒、提示词注入、越狱与鲁棒防御）"

# 3. Obsidian 02_Wiki/ 预设专题演进页（AI 入库时会优先归类并增量更新这些专题，必要时也会自动新建）
default_wiki_topics:
  - "大厂前沿与LLM核心架构"
  - "LLM-Agent架构与规划"
  - "Agent记忆与工具调用"
  - "Agent安全-攻击与防御演进"
  - "LLM安全-越狱与提示词注入"
```

> **提示**：`.env` 和 `vault/` 均已写入 `.gitignore`，不会泄露你的 API Key 或个人知识库数据。

---

## 快速启动

### 方式一：本地直接运行（推荐）

#### 1. 安装后端依赖（Python 3.10+）
```bash
pip install -r requirements.txt
```

#### 2. 构建前端（Node.js 18+）
```bash
cd frontend-web
npm install
npm run build
cd ..
```

#### 3. 启动服务
```bash
uvicorn backend.app:app --host 0.0.0.0 --port 8765
```
或直接运行根目录启动脚本：
- Windows：双击或运行 `start.bat`
- macOS / Linux：运行 `./start.sh`

启动后在浏览器访问 `http://127.0.0.1:8765` 即可使用。

### 方式二：Docker Compose 一键部署

确保已配置好 `.env` 和 `profile.yaml` 后运行：

```bash
docker compose up -d --build
```

### 运行自动化冒烟测试
```bash
python scripts/smoke_test.py
```

---

## 手机 / 平板远程访问（Tailscale + PWA）

```powershell
tailscale serve --bg 8765
```

用手机 Chrome / Edge 或 iPad Safari 打开 Tailscale 分配的 `https://<your-host>.ts.net/` 即可随时随地全屏使用并同步回电脑 Obsidian（建议同时在 `.env` 中设置 `ACCESS_TOKEN` 保护远程访问）。
