# AI 知识库 Agent

**面向个人学习和知识整理的结构感知 RAG 知识库，将分散资料转化为可审核、可检索、可溯源和可持续练习的知识资产。**

[界面预览](#界面预览) · [功能](#核心功能) · [快速开始](#快速开始) · [配置](#关键配置) · [架构](#系统架构) · [本地开发](#本地开发)

## 界面预览

![AI 知识库 Agent 主工作台](docs/images/workspace.png)

主工作台将 Agent 对话、知识检索、知识录入、类型管理、审核中心和错题复习统一到一个入口。

## 快速体验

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

演示栈会自动创建三类示例知识、一个待审核批次和一条审核通知。仓库当前不提供公网 Demo，按本节启动后可直接在本地体验。

> 公网演示建议使用独立的模型 API Key，并设置调用额度。项目当前没有内置多租户限流，不适合直接承载大规模匿名流量。

## 核心功能

| 能力 | 说明 |
| --- | --- |
| 多格式录入 | 支持 PDF、DOCX、TXT 和直接文本，后台异步完成文本提取与整理 |
| 结构感知切块 | AI 根据有限结构样本选择策略，代码按标题、段落和问答边界完成切分 |
| 多知识点提取 | 单个文本块可以拆出多个知识点，分别生成标题、摘要、标签和类型建议 |
| 人工审核入库 | AI 审核结果先进入待审核区，用户可单条或批量通过、修改、分类、删除 |
| 受控 Agent | LangGraph `plan → act` 有界循环，工具按只读、写入和高风险分级 |
| 高风险确认 | 删除、正式知识修改、类型合并等操作先持久化，再等待用户确认 |
| 可溯源 RAG | 用户隔离检索，支持 Embedding 优先、关键词降级和 `[知识#ID]` 引用 |
| 流式交互 | SSE 推送规划、工具执行和回答阶段，最终答案逐 Token 返回 |
| 学习闭环 | 支持选择题、填空题、简答题、提示、详解、自动评分和错题本 |
| 异步任务 | 保存任务阶段、事件、Token 和耗时，页面切换后可以恢复查看进度 |

### 最小使用流程

```text
登录演示账号 → 在“录入知识”上传文档或粘贴文本
→ 等待 AI 生成待审核草稿 → 在“待审核”修改并批准
→ 返回主页向 Agent 提问 → 获得带 [知识#ID] 溯源的答案
```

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

### 1. 克隆项目

```bash
git clone <repository-url>
cd personal-knowledge-agent
```

### 2. 准备 Docker 环境变量

PowerShell：

```powershell
Copy-Item .env.example .env
```

macOS / Linux：

```bash
cp .env.example .env
```

在根目录 `.env` 中至少填写聊天与 Embedding 模型配置，将示例值替换为真实配置：

```env
OPENAI_API_KEY=replace-with-your-api-key
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_MODEL=gpt-4.1-mini
OPENAI_EMBEDDING_BASE_URL=
OPENAI_EMBEDDING_API_KEY=
OPENAI_EMBEDDING_MODEL=text-embedding-3-small
```

聊天模型和 Embedding 模型可以使用不同供应商。未配置
`OPENAI_EMBEDDING_BASE_URL` 和 `OPENAI_EMBEDDING_API_KEY` 时，会回退到通用
`OPENAI_BASE_URL` 和 `OPENAI_API_KEY`。

没有云端 Embedding 服务时，可以使用本地 Ollama：

```bash
ollama pull qwen3-embedding:latest
```

```env
OPENAI_EMBEDDING_BASE_URL=http://host.docker.internal:11434/v1
OPENAI_EMBEDDING_API_KEY=ollama
OPENAI_EMBEDDING_MODEL=qwen3-embedding:latest
```

本地直接运行后端时，将地址改为 `http://127.0.0.1:11434/v1`。

正式公网部署还应：

- 更换 `SECRET_KEY`、数据库密码和演示账号密码；
- 使用 HTTPS 并将 `COOKIE_SECURE` 设置为 `true`；
- 模型不可用时可设置 `SEED_DEMO=true` 使用预置知识浏览界面；
- 生产环境不需要自动演示数据时设置 `SEED_DEMO=false`。

### 3. 启动演示栈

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

### 4. 访问服务

- Web 应用：`http://localhost:8080`
- API 文档：`http://localhost:8080/docs`
- 健康检查：`http://localhost:8080/api/health`

默认演示账号：

```text
邮箱：demo@example.com
密码：Demo123456!
```

## 关键配置

Docker 开发读取根目录 `.env`；本地运行后端读取 `backend/.env`。两者字段和用途如下：

| 变量 | 必填 | 作用 |
| --- | :---: | --- |
| `OPENAI_API_KEY` | 是 | 聊天模型的 API Key |
| `OPENAI_BASE_URL` | 是 | OpenAI 兼容聊天接口地址，例如 `https://api.openai.com/v1` |
| `OPENAI_MODEL` | 是 | 聊天模型名称 |
| `OPENAI_EMBEDDING_BASE_URL` | 否 | 独立 Embedding 地址；留空时回退到 `OPENAI_BASE_URL` |
| `OPENAI_EMBEDDING_API_KEY` | 否 | 独立 Embedding Key；留空时回退到 `OPENAI_API_KEY` |
| `OPENAI_EMBEDDING_MODEL` | 否 | Embedding 模型名称，默认 `text-embedding-3-small` |
| `SECRET_KEY` | 是 | JWT 签名密钥，生产环境至少使用 32 位随机字符 |
| `COOKIE_SECURE` | 生产必填 | HTTPS 部署时设为 `true` |
| `DB_NAME` / `DB_USER` / `DB_PASSWORD` | 生产必填 | Docker 演示栈的 MySQL 数据库和业务账号 |
| `DB_HOST` / `DB_PORT` | 本地必填 | 本地运行后端时的 MySQL 地址；Docker 内固定为 `mysql:3306` |
| `SEED_DEMO` | 否 | Docker 演示是否写入示例知识、审核批次和通知 |
| `DEMO_EMAIL` / `DEMO_PASSWORD` | 否 | 演示账号配置；公网部署前应修改 |

完整可调参数见 [`.env.example`](.env.example) 与 [`backend/.env.example`](backend/.env.example)。切块、审核并发和上下文阈值位于 `backend/.env.example`；Docker 运行时可继续通过 `docker-compose.yml` 的 `environment` 转发生效。

## 本地开发

本地运行需要 Python 3.11+、Node.js 22.18+、MySQL 8，以及任意 OpenAI 兼容模型服务。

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

答案质量、输入 Token 和完整 RAG 耗时评测：

```bash
cd backend
python -m evals.run_rag_answer_eval --concurrency 4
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
│   ├── evals/            # 检索、回答质量与延迟评测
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
├── docs/images/          # README 界面截图
├── docker-compose.yml
├── .env.example
└── backend/.env.example
```

## 关键设计

### 控制信息与数据源分离

长文本录入时，后端把用户指令与原文分离。Agent 规划上下文只包含 `source_message_id`、字数和用户要求，工具再从数据库读取原始文本，避免整篇文档进入规划模型并被重新生成一次。

### AI 决定策略，代码负责执行

AI 只查看有限结构样本并选择分块策略，不直接输出字符偏移量。代码根据问答、标题、段落和句子结构完成切块，保证结果可校验且不受模型输出格式影响。

### Human-in-the-loop

AI 审核结果不会直接入库。删除、分类合并、正式知识修改等高风险工具会先生成确认动作，只有用户确认后才执行。

## Roadmap

- [x] LangGraph 有界 Agent、工具权限分级与高风险操作确认
- [x] 结构感知切块、并发 AI 审核、人工批准与 Embedding 回填
- [x] 用户隔离检索、引用溯源、SSE 状态和离线评测
- [ ] 使用 Redis 队列替换进程内后台任务，支持多实例执行与事件广播
- [ ] 将应用层向量计算迁移到 pgvector 或 Qdrant，支持更大知识规模

## 已知限制

- 后台任务执行器目前是进程内 `asyncio`，服务重启会将遗留任务标记为失败；
- 检索在应用层计算 JSON Embedding 余弦相似度，适合个人规模数据，不适合百万级知识库；
- 公开演示未实现租户级限流和独立预算控制；
- 文件解析质量依赖 PDF/DOCX 的原始排版。

## 许可证

当前仓库未声明开源许可证。如需公开发布，请根据实际使用场景补充 MIT、Apache-2.0 或其他许可证文件。
