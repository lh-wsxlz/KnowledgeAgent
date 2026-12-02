# 个人知识库 Agent

一个面向个人学习和知识整理的 AI 知识库：支持文档录入、AI 审核、结构化知识抽取、RAG 问答、工具调用 Agent 和错题复习。

[功能](#核心功能) · [在线演示](#在线演示) · [快速开始](#快速开始) · [架构](#系统架构) · [本地开发](#本地开发)

## 在线演示

仓库内置了可直接部署的 Docker 演示栈，包含 MySQL、FastAPI、Nginx 和 Vue：

```bash
docker compose up --build -d
```

启动完成后访问 **http://localhost:8080**。

默认演示账号由根目录 `.env` 控制：

```text
邮箱：demo@example.com
密码：Demo123456!
```

演示栈会自动创建三类示例知识、一个待审核批次和一条审核通知。部署到公网服务器后，把 `localhost:8080` 替换为服务器域名即可；实际公网地址需要在完成部署后补充到本节。

> 公网演示建议使用独立的模型 API Key，并设置调用额度。项目当前没有内置多租户限流，不适合直接承载大规模匿名流量。

## 核心功能

- PDF、DOCX、TXT 和直接文本录入；
- 长文本控制信息与原始数据分离，避免 Agent 重复读取和生成全文；
- AI 根据结构样本选择切块策略，再由代码执行可校验的切分；
- 一个文本块可提取多个知识点，每个知识点独立生成标题、内容和分类；
- AI 审核结果先进入待审核区，用户确认后才正式入库；
- 审核列表与知识库支持批量分类、删除、通过和 AI 修订；
- 用户隔离的 Embedding + 关键词检索，回答附带知识来源；
- LangGraph Agent 支持工具调用、最多 5 步 ReAct 循环和高风险操作确认；
- 检索问答、随堂提问、错题本、上下文压缩和 Token/耗时观测；
- 异步任务、状态持久化、SSE 进度推送和页面切换后状态恢复。

## 技术栈

| 层次 | 技术 |
| --- | --- |
| 前端 | Vue 3、TypeScript、Vite、Pinia、Vue Router |
| 后端 | FastAPI、SQLAlchemy Async、Pydantic |
| Agent | LangGraph、ReAct 风格有界工具循环 |
| 数据库 | MySQL 8、aiomysql、Alembic |
| RAG | AI 审核、结构感知切块、Embedding、用户隔离检索 |
| 实时状态 | SSE、持久化任务事件、前端轮询恢复 |
| 部署 | Docker Compose、Nginx |

## 系统架构

```mermaid
flowchart LR
    U[Vue 3 前端] --> N[Nginx]
    N --> A[FastAPI API]
    A --> G[LangGraph Agent]
    A --> T[异步入库任务]
    T --> C[结构与问答感知切块]
    C --> R[AI 审核与知识点抽取]
    R --> Q[(待审核草稿)]
    Q --> K[(正式知识库)]
    A --> E[Embedding / 关键词检索]
    E --> G
    A --> M[(MySQL)]
```

### 知识录入数据流

```text
文本 / 文件
→ 提取与规范化
→ AI 结构采样
→ 代码执行切块策略
→ 每个文本块提取多个知识点
→ AI 分类、标签和审核建议
→ 用户批量审核
→ 正式入库并生成 Embedding
```

### Agent 数据流

```text
用户请求
→ LangGraph 规划
→ 只读 / 写入 / 高风险工具
→ 高风险动作进入确认卡片
→ 用户确认后执行
→ 保存对话、引用和动作结果
```

## 快速开始

### 1. 准备环境变量

PowerShell：

```powershell
Copy-Item .env.example .env
```

macOS / Linux：

```bash
cp .env.example .env
```

至少填写以下模型配置：

```text
OPENAI_API_KEY=...
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_MODEL=...
OPENAI_EMBEDDING_BASE_URL=https://api.openai.com/v1
OPENAI_EMBEDDING_API_KEY=...
OPENAI_EMBEDDING_MODEL=text-embedding-3-small
```

聊天模型和 Embedding 模型可以使用不同供应商。未配置
`OPENAI_EMBEDDING_BASE_URL` 和 `OPENAI_EMBEDDING_API_KEY` 时，会回退到通用
`OPENAI_BASE_URL` 和 `OPENAI_API_KEY`。

没有云端 Embedding 服务时，可以使用本地 Ollama：

```bash
ollama pull bge-m3
```

```text
OPENAI_EMBEDDING_BASE_URL=http://host.docker.internal:11434/v1
OPENAI_EMBEDDING_API_KEY=ollama
OPENAI_EMBEDDING_MODEL=bge-m3
```

本地直接运行后端时，将地址改为 `http://127.0.0.1:11434/v1`。

正式公网部署还应：

- 更换 `SECRET_KEY`、数据库密码和演示账号密码；
- 使用 HTTPS 并将 `COOKIE_SECURE` 设置为 `true`；
- 模型不可用时可设置 `SEED_DEMO=true` 使用预置知识浏览界面；
- 生产环境不需要自动演示数据时设置 `SEED_DEMO=false`。

### 2. 启动演示栈

```bash
docker compose up --build -d
```

查看日志：

```bash
docker compose logs -f backend
```

停止服务：

```bash
docker compose down
```

停止并删除演示数据库：

```bash
docker compose down -v
```

### 3. 访问服务

- Web 应用：`http://localhost:8080`
- API 文档：`http://localhost:8080/docs`
- 健康检查：`http://localhost:8080/api/health`

## 本地开发

### 后端

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
alembic upgrade head
uvicorn app.main:app --reload
```

默认地址为 `http://127.0.0.1:8000`，API 文档位于 `/docs`。

### 前端

```bash
cd frontend
npm ci
npm run dev
```

开发服务器会把 `/api` 代理到 `http://127.0.0.1:8000`。

### 测试

```bash
cd backend
python -m unittest discover -s tests -p "test_*.py"
```

检索质量测评：

```bash
cd backend
python -m evals.run_rag_eval --mode auto
```

测试集说明和最近报告见 [`backend/evals/README.md`](backend/evals/README.md)。

为已有已审核知识补齐向量：

```bash
cd backend
python -m scripts.backfill_embeddings --dry-run
python -m scripts.backfill_embeddings
```

`--force` 可以重新生成已有向量，`--user-id` 可以只处理指定用户。

```bash
cd frontend
npm run type-check
npm run build-only
```

## 目录结构

```text
.
├── backend/
│   ├── app/
│   │   ├── api/          # 认证、知识库、Agent、管理员接口
│   │   ├── models/       # SQLAlchemy 数据模型
│   │   ├── schemas/      # Pydantic 请求与响应模型
│   │   └── services/     # Agent 辅助、切块、入库、AI 客户端
│   ├── migrations/       # Alembic 数据库迁移
│   ├── scripts/          # 管理脚本与演示数据
│   ├── tests/            # 后端测试
│   └── Dockerfile
├── frontend/
│   ├── src/api/          # 前端 API 封装
│   ├── src/view/         # 页面
│   ├── src/components/   # 通用组件
│   ├── nginx.conf
│   └── Dockerfile
├── docker-compose.yml
└── .env.example
```

## 关键设计

### 控制信息与数据源分离

长文本录入时，后端把用户指令与原文分离。Agent 规划上下文只包含 `source_message_id`、字数和用户要求，工具再从数据库读取原始文本，避免整篇文档进入规划模型并被重新生成一次。

### AI 决定策略，代码负责执行

AI 只查看有限结构样本并选择分块策略，不直接输出字符偏移量。代码根据问答、标题、段落和句子结构完成切块，保证结果可校验且不受模型输出格式影响。

### Human-in-the-loop

AI 审核结果不会直接入库。删除、分类合并、正式知识修改等高风险工具会先生成确认动作，只有用户确认后才执行。

## 已知限制

- 后台任务执行器目前是进程内 `asyncio`，服务重启会将遗留任务标记为失败；
- 检索在应用层计算 JSON Embedding 余弦相似度，适合个人规模数据，不适合百万级知识库；
- 公开演示未实现租户级限流和独立预算控制；
- 文件解析质量依赖 PDF/DOCX 的原始排版。

## 许可证

当前仓库未声明开源许可证。如需公开发布，请根据实际使用场景补充 MIT、Apache-2.0 或其他许可证文件。
