# Paper Wiki v3.0 · 前沿论文发现流与 Obsidian LLM Wiki 工作台

> 将每日 arXiv / HuggingFace 前沿论文、沉浸式微精读发现流、双栏连续滚动 PDF 深度精读，与 **Obsidian LLM Wiki** 双链知识库打通的个人科研工作台。

## 核心特性

### 1. 沉浸式前沿论文发现流（Discovery Feed）
- **6 大专享频道**：`全部前沿` · `CCF-A & 顶会` · `大厂 & LLM` · `Agent 架构` · `安全攻防` · `开源代码`。
- **三层秒开缓存**：后端启动错峰预热 + 本地磁盘缓存 + 前端 `localStorage` SWR 秒开，并按频道独立记忆阅读进度。
- **高留存微精读卡片**：核心亮点 + 举个栗子 + 技术坐标 + `01 问题 / 02 方法三板斧 / 03 结论` + 可带走的启发 + 硬核锐评 + 官方 GitHub `Code` 直达。
- **零额度「黑话秒懂」**：点击论文关键词直接走 Wikipedia / DuckDuckGo 瞬时查词，不消耗任何大模型额度。
- **丝滑手势闭环**：右滑收藏至「想看书架」（零 LLM 消耗）、左滑降权减少同类推荐、停留 2 秒自动记已读防重复。
- **三套主题 + 主题自适应 PNG 分享图**：`极简白` / `暗夜` / `黑金水墨`（宣纸毛玻璃 + 朱砂小印章）。

### 2. 双栏 PDF 深度精读（Reader）
- **0ms 零等待进入**：点「立即精读」直接先看原版连续滚动 PDF，后台同步完成深度解析并无感刷新。
- **人机协同阅读**：PDF 连续滚动 + 目录跳转 + 一键「适宽」+ 底部无遮挡划词（解释 / 翻译 / 摘录）+ 一键「讲透本页」图表公式拆解。
- **个人批注与跨论文关联**：基于向量模型（Embedding）自动推荐历史相似论文，支持多篇论文结构化对比矩阵。

### 3. Obsidian LLM Wiki 知识库
- 遵循 **Karpathy LLM Wiki** 理念，精读与对比矩阵一键沉淀至独立 Obsidian Vault：
  - `00_Inbox/`：每日收录流水
  - `01_Papers/`：单篇精读笔记、原版 PDF 与图表素材
  - `02_Wiki/`：`_Index.md` 总索引、专题综述页、`Concepts/` 概念卡片与多篇对比矩阵（自动 `[[双链]]` + Git 快照）
  - `03_Weekly/`：周报沉淀
- 工作台内置 **「今日回顾」** 卡片，每天推送 1 条历史精读核心启发，防止论文“收藏即吃灰”。

---

## 技术架构

- **前端**：React 18 + Vite 5 + Tailwind CSS 3 + PDF.js + Lucide Icons（`frontend-web/`）
- **后端**：Python 3.12 + FastAPI + Uvicorn + PyMuPDF（`backend/`）
- **存储**：SQLite WAL（书架 / 已读 / 推荐权重 / 批注 / 向量）+ Obsidian Markdown Vault
- **可靠性**：React 全局 `ErrorBoundary` + 后端 LLM 模型自动降级链 + `scripts/smoke_test.py` 自动化冒烟测试

---

## 快速启动

### 1. 配置环境变量
复制 `.env.example` 为 `.env`（或新建 `.env`），填入你的 OpenAI 兼容接口信息：

```env
OPENAI_BASE_URL=https://your-openai-compatible-endpoint/v1
OPENAI_API_KEY=your_api_key
OPENAI_MODEL=beam-contributor
FEED_MODEL=beam-contributor
EMBEDDING_MODEL=qwen3-embedding-8b
VAULT_PATH=./vault
PORT=8765
```

### 2. 构建前端
```bash
cd frontend-web
npm install
npm run build
```

### 3. 启动后端服务
```bash
uvicorn backend.app:app --host 0.0.0.0 --port 8765
```

访问 `http://127.0.0.1:8765` 即可使用。

### 4. 运行自动化冒烟测试
```bash
python scripts/smoke_test.py
```

---

## 手机 / 平板远程访问（Tailscale + PWA）
```powershell
tailscale serve --bg 8765
```
用手机 Chrome / Edge 或 iPad Safari 打开 Tailscale 分配的 `https://<your-host>.ts.net/` 即可随时随地全屏使用并同步回电脑 Obsidian。
