# RAG 检索测评报告

- 生成时间：2026-12-17T13:12:54.912391+00:00
- 请求模式：embedding
- 实际模式：embedding
- 知识条目：60
- 测试问题：75
- 可回答题：64
- Embedding 错误：无

## 指标

| 指标 | 结果 |
| --- | ---: |
| Hit@3 | 100.00% |
| Recall@3 | 95.18% |
| Precision@3 | 33.85% |
| MRR@3 | 0.9766 |
| nDCG@3 | 0.9481 |
| Hit@4 | 100.00% |
| Recall@4 | 96.22% |
| Precision@4 | 26.17% |
| MRR@4 | 0.9766 |
| nDCG@4 | 0.9545 |
| P50 延迟 | 0.4142s |
| P95 延迟 | 0.4389s |

## 隔离检查

- 跨用户、未审核、已删除知识隔离：通过

## 逐题结果

| 用例 | 标签 | Hit@3 | Recall@3 | Hit@4 | Recall@4 | MRR | 检索结果 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| direct-mvcc | direct, mysql | 1 | 1.00 | 1 | 1.00 | 1.00 | MySQL MVCC 如何实现一致性读；redo、undo 与 binlog；事务隔离级别；MySQL 间隙锁与幻读 |
| paraphrase-mvcc | paraphrase, mysql | 1 | 1.00 | 1 | 1.00 | 1.00 | MySQL MVCC 如何实现一致性读；ORM 的 N+1 查询问题；事务隔离级别；MySQL 间隙锁与幻读 |
| direct-left-prefix | direct, mysql | 1 | 1.00 | 1 | 1.00 | 1.00 | 联合索引的最左前缀原则；MySQL 覆盖索引与回表；ORM 的 N+1 查询问题；MySQL EXPLAIN 执行计划 |
| paraphrase-left-prefix | paraphrase, mysql | 1 | 1.00 | 1 | 1.00 | 1.00 | 联合索引的最左前缀原则；MySQL 覆盖索引与回表；ORM 的 N+1 查询问题；MySQL EXPLAIN 执行计划 |
| direct-chunking | direct, rag | 1 | 1.00 | 1 | 1.00 | 1.00 | 结构感知 RAG 切块；长文本与规划上下文隔离；PDF 与 DOCX 文本提取；切块重叠窗口 |
| direct-agent-loop | direct, agent | 1 | 1.00 | 1 | 1.00 | 1.00 | LangGraph 有界 Agent 循环；长文本与规划上下文隔离；Agent 工具权限分级；高风险 Agent 操作的人工确认 |
| direct-hitl | direct, agent, safety | 1 | 1.00 | 1 | 1.00 | 1.00 | 高风险 Agent 操作的人工确认；知识库用户隔离；知识草稿批量审核；错题本记录与评分 |
| paraphrase-hitl | paraphrase, agent, safety | 1 | 1.00 | 1 | 1.00 | 1.00 | 高风险 Agent 操作的人工确认；知识草稿批量审核；长文本与规划上下文隔离；知识库用户隔离 |
| direct-redis-sse | direct, infrastructure | 1 | 1.00 | 1 | 1.00 | 1.00 | Redis 支持多实例任务和 SSE；Server-Sent Events 流式推送；入库任务状态与页面恢复；WebSocket 双向通信 |
| direct-vector-db | direct, rag | 1 | 1.00 | 1 | 1.00 | 1.00 | 向量数据库的适用场景；向量索引与 Top-K 检索；Embedding 与关键词混合检索；知识库用户隔离 |
| direct-auth | direct, security | 1 | 1.00 | 1 | 1.00 | 1.00 | JWT Cookie 与 CSRF 防护；访问令牌与刷新令牌；CSRF 与 XSS 的区别；认证接口限流 |
| direct-async-db | direct, backend | 1 | 1.00 | 1 | 1.00 | 1.00 | 异步 SQLAlchemy 与 aiomysql；SQLAlchemy Session 生命周期；ORM 的 N+1 查询问题；消息队列与后台任务 |
| direct-file-parse | direct, ingestion | 1 | 1.00 | 1 | 1.00 | 1.00 | PDF 与 DOCX 文本提取；长文本与规划上下文隔离；结构感知 RAG 切块；知识草稿批量审核 |
| paraphrase-context | paraphrase, agent | 1 | 1.00 | 1 | 1.00 | 0.50 | 上下文 Token 预算；长对话上下文压缩；长上下文中间信息衰减；长文本与规划上下文隔离 |
| direct-isolation | direct, security | 1 | 1.00 | 1 | 1.00 | 1.00 | 知识库用户隔离；高风险 Agent 操作的人工确认；知识草稿批量审核；长文本与规划上下文隔离 |
| paraphrase-isolation | paraphrase, security | 1 | 1.00 | 1 | 1.00 | 1.00 | 知识库用户隔离；高风险 Agent 操作的人工确认；知识草稿批量审核；Embedding 与关键词混合检索 |
| direct-fallback | direct, fallback | 1 | 1.00 | 1 | 1.00 | 1.00 | Embedding 与关键词混合检索；知识库用户隔离；高风险 Agent 操作的人工确认；知识草稿批量审核 |
| direct-task-recovery | direct, reliability | 1 | 1.00 | 1 | 1.00 | 1.00 | 入库任务状态与页面恢复；后台任务幂等键；Redis 支持多实例任务和 SSE；知识草稿批量审核 |
| direct-prompt-injection | direct, agent, safety | 1 | 1.00 | 1 | 1.00 | 1.00 | 长文本与规划上下文隔离；LangGraph 有界 Agent 循环；长对话上下文压缩；长上下文中间信息衰减 |
| multi-security-context | multi, agent | 1 | 0.33 | 1 | 0.33 | 1.00 | Agent 工具权限分级；上下文 Token 预算；高风险 Agent 操作的人工确认；LangGraph 有界 Agent 循环 |
| multi-reliable-site | multi, infrastructure | 1 | 0.33 | 1 | 0.67 | 1.00 | 知识库用户隔离；知识草稿批量审核；高风险 Agent 操作的人工确认；入库任务状态与页面恢复 |
| direct-python-gil | direct, python | 1 | 1.00 | 1 | 1.00 | 1.00 | Python GIL 与多线程；asyncio 事件循环与协程调度；ORM 的 N+1 查询问题；消息队列与后台任务 |
| paraphrase-asyncio | paraphrase, python | 1 | 1.00 | 1 | 1.00 | 1.00 | asyncio 事件循环与协程调度；消息队列与后台任务；异步 SQLAlchemy 与 aiomysql；Redis 支持多实例任务和 SSE |
| direct-session-lifecycle | direct, backend | 1 | 1.00 | 1 | 1.00 | 1.00 | SQLAlchemy Session 生命周期；异步 SQLAlchemy 与 aiomysql；ORM 的 N+1 查询问题；FastAPI 依赖注入 |
| direct-connection-pool | direct, backend | 1 | 1.00 | 1 | 1.00 | 1.00 | 数据库连接池；ORM 的 N+1 查询问题；异步 SQLAlchemy 与 aiomysql；向量数据库的适用场景 |
| paraphrase-fastapi-dependencies | paraphrase, backend | 1 | 1.00 | 1 | 1.00 | 1.00 | FastAPI 依赖注入；异步 SQLAlchemy 与 aiomysql；认证接口限流；Pydantic 请求响应校验 |
| direct-pydantic-validation | direct, backend | 1 | 1.00 | 1 | 1.00 | 1.00 | Pydantic 请求响应校验；FastAPI 依赖注入；异步 SQLAlchemy 与 aiomysql；Function Calling 与结构化工具调用 |
| direct-alembic | direct, backend | 1 | 1.00 | 1 | 1.00 | 1.00 | Alembic 数据库迁移；数据库增量迁移；异步 SQLAlchemy 与 aiomysql；SQLAlchemy Session 生命周期 |
| direct-transaction | direct, database | 1 | 1.00 | 1 | 1.00 | 1.00 | 数据库事务提交与回滚；redo、undo 与 binlog；数据库事务 ACID；事务隔离级别 |
| paraphrase-n-plus-one | paraphrase, database | 1 | 1.00 | 1 | 1.00 | 1.00 | ORM 的 N+1 查询问题；数据库连接池；MySQL EXPLAIN 执行计划；MySQL 覆盖索引与回表 |
| direct-refresh-token | direct, security | 1 | 1.00 | 1 | 1.00 | 1.00 | 访问令牌与刷新令牌；认证接口限流；JWT Cookie 与 CSRF 防护；上下文 Token 预算 |
| direct-idempotency | direct, backend | 1 | 1.00 | 1 | 1.00 | 1.00 | 接口幂等与重复请求；后台任务幂等键；数据库事务提交与回滚；ORM 的 N+1 查询问题 |
| direct-cosine | direct, rag | 1 | 1.00 | 1 | 1.00 | 1.00 | Embedding 余弦相似度；Embedding 与关键词混合检索；向量数据库的适用场景；向量索引与 Top-K 检索 |
| direct-vector-index | direct, rag | 1 | 1.00 | 1 | 1.00 | 0.50 | 向量数据库的适用场景；向量索引与 Top-K 检索；MySQL 覆盖索引与回表；Embedding 与关键词混合检索 |
| paraphrase-chunk-overlap | paraphrase, rag | 1 | 1.00 | 1 | 1.00 | 1.00 | 切块重叠窗口；结构感知 RAG 切块；长文本与规划上下文隔离；PDF 与 DOCX 文本提取 |
| direct-bm25 | direct, rag | 1 | 1.00 | 1 | 1.00 | 1.00 | BM25 关键词检索；Embedding 与关键词混合检索；向量数据库的适用场景；RRF 混合检索融合 |
| direct-rrf | direct, rag | 1 | 1.00 | 1 | 1.00 | 1.00 | RRF 混合检索融合；Embedding 与关键词混合检索；向量索引与 Top-K 检索；向量数据库的适用场景 |
| direct-rag-metrics | direct, evaluation | 1 | 1.00 | 1 | 1.00 | 1.00 | RAG 检索评价指标；RRF 混合检索融合；BM25 关键词检索；Embedding 与关键词混合检索 |
| paraphrase-citation-faithfulness | paraphrase, rag, safety | 1 | 1.00 | 1 | 1.00 | 1.00 | 引用编号与回答忠实性；知识草稿批量审核；知识库用户隔离；错题本记录与评分 |
| direct-lost-in-middle | direct, rag | 1 | 1.00 | 1 | 1.00 | 1.00 | 长上下文中间信息衰减；长文本与规划上下文隔离；长对话上下文压缩；上下文 Token 预算 |
| direct-structured-json | direct, agent | 1 | 1.00 | 1 | 1.00 | 1.00 | 结构化输出与 JSON 校验；Pydantic 请求响应校验；Function Calling 与结构化工具调用；长文本与规划上下文隔离 |
| direct-temperature | direct, llm | 1 | 1.00 | 1 | 1.00 | 1.00 | 模型 temperature 参数；结构化输出与 JSON 校验；长文本与规划上下文隔离；高风险 Agent 操作的人工确认 |
| direct-token-budget | direct, rag, token | 1 | 1.00 | 1 | 1.00 | 1.00 | 上下文 Token 预算；长上下文中间信息衰减；长对话上下文压缩；长文本与规划上下文隔离 |
| direct-function-calling | direct, agent | 1 | 1.00 | 1 | 1.00 | 1.00 | Function Calling 与结构化工具调用；结构化输出与 JSON 校验；Pydantic 请求响应校验；模型 temperature 参数 |
| direct-btree | direct, mysql | 1 | 1.00 | 1 | 1.00 | 1.00 | MySQL InnoDB B+ 树索引；MySQL 覆盖索引与回表；MySQL MVCC 如何实现一致性读；MySQL EXPLAIN 执行计划 |
| direct-covering-index | direct, mysql | 1 | 1.00 | 1 | 1.00 | 1.00 | MySQL 覆盖索引与回表；MySQL EXPLAIN 执行计划；联合索引的最左前缀原则；MySQL InnoDB B+ 树索引 |
| direct-acid | direct, database | 1 | 1.00 | 1 | 1.00 | 1.00 | 数据库事务 ACID；数据库事务提交与回滚；事务隔离级别；redo、undo 与 binlog |
| direct-isolation-levels | direct, mysql, database | 1 | 1.00 | 1 | 1.00 | 1.00 | 事务隔离级别；数据库事务 ACID；数据库事务提交与回滚；知识库用户隔离 |
| direct-gap-lock | direct, mysql | 1 | 1.00 | 1 | 1.00 | 1.00 | MySQL 间隙锁与幻读；事务隔离级别；MySQL MVCC 如何实现一致性读；接口幂等与重复请求 |
| direct-mysql-logs | direct, mysql | 1 | 1.00 | 1 | 1.00 | 1.00 | redo、undo 与 binlog；数据库事务提交与回滚；数据库事务 ACID；事务隔离级别 |
| direct-explain | direct, mysql | 1 | 1.00 | 1 | 1.00 | 1.00 | MySQL EXPLAIN 执行计划；ORM 的 N+1 查询问题；MySQL 覆盖索引与回表；数据库连接池 |
| paraphrase-sse | paraphrase, backend | 1 | 1.00 | 1 | 1.00 | 1.00 | Server-Sent Events 流式推送；长文本与规划上下文隔离；WebSocket 双向通信；Redis 支持多实例任务和 SSE |
| direct-websocket | direct, backend | 1 | 1.00 | 1 | 1.00 | 1.00 | WebSocket 双向通信；Server-Sent Events 流式推送；Redis 支持多实例任务和 SSE；CSRF 与 XSS 的区别 |
| paraphrase-cors | paraphrase, security | 1 | 1.00 | 1 | 1.00 | 1.00 | CORS 跨域请求与预检；JWT Cookie 与 CSRF 防护；ORM 的 N+1 查询问题；CSRF 与 XSS 的区别 |
| direct-password-hash | direct, security | 1 | 1.00 | 1 | 1.00 | 1.00 | 密码哈希与 Argon2；认证接口限流；JWT Cookie 与 CSRF 防护；高风险 Agent 操作的人工确认 |
| direct-rate-limit | direct, security | 1 | 1.00 | 1 | 1.00 | 1.00 | 认证接口限流；JWT Cookie 与 CSRF 防护；接口幂等与重复请求；知识库用户隔离 |
| direct-soft-delete | direct, database | 1 | 1.00 | 1 | 1.00 | 1.00 | 数据库软删除；高风险 Agent 操作的人工确认；知识草稿批量审核；知识库用户隔离 |
| direct-docker-compose | direct, devops | 1 | 1.00 | 1 | 1.00 | 1.00 | Docker Compose 本地编排；Redis 支持多实例任务和 SSE；FastAPI 依赖注入；消息队列与后台任务 |
| direct-redis-cache | direct, infrastructure | 1 | 1.00 | 1 | 1.00 | 1.00 | Redis 缓存；数据库连接池；Redis 支持多实例任务和 SSE；ORM 的 N+1 查询问题 |
| direct-message-queue | direct, infrastructure | 1 | 1.00 | 1 | 1.00 | 1.00 | 消息队列与后台任务；后台任务幂等键；Redis 支持多实例任务和 SSE；长对话上下文压缩 |
| paraphrase-idempotent-job | paraphrase, reliability | 1 | 1.00 | 1 | 1.00 | 1.00 | 后台任务幂等键；消息队列与后台任务；知识库用户隔离；接口幂等与重复请求 |
| multi-agent-long-text | multi, agent, rag | 1 | 0.33 | 1 | 0.67 | 1.00 | 长文本与规划上下文隔离；长对话上下文压缩；长上下文中间信息衰减；结构感知 RAG 切块 |
| multi-task-idempotency | multi, backend, reliability | 1 | 0.67 | 1 | 0.67 | 1.00 | 后台任务幂等键；接口幂等与重复请求；消息队列与后台任务；数据库事务 ACID |
| multi-retrieval-system | multi, rag, evaluation | 1 | 0.25 | 1 | 0.25 | 0.50 | Embedding 与关键词混合检索；RAG 检索评价指标；结构感知 RAG 切块；RRF 混合检索融合 |
| no-answer-kubernetes | unanswerable | 0 | 0.00 | 0 | 0.00 | 0.00 | 高风险 Agent 操作的人工确认；向量数据库的适用场景；认证接口限流；数据库连接池 |
| no-answer-react | unanswerable | 0 | 0.00 | 0 | 0.00 | 0.00 | 高风险 Agent 操作的人工确认；ORM 的 N+1 查询问题；Redis 支持多实例任务和 SSE；JWT Cookie 与 CSRF 防护 |
| no-answer-kafka | unanswerable | 0 | 0.00 | 0 | 0.00 | 0.00 | 后台任务幂等键；Redis 支持多实例任务和 SSE；消息队列与后台任务；ORM 的 N+1 查询问题 |
| no-answer-rust | unanswerable | 0 | 0.00 | 0 | 0.00 | 0.00 | FastAPI 依赖注入；结构感知 RAG 切块；LangGraph 有界 Agent 循环；引用编号与回答忠实性 |
| no-answer-graphql | unanswerable | 0 | 0.00 | 0 | 0.00 | 0.00 | ORM 的 N+1 查询问题；LangGraph 有界 Agent 循环；FastAPI 依赖注入；Embedding 与关键词混合检索 |
| no-answer-terraform | unanswerable | 0 | 0.00 | 0 | 0.00 | 0.00 | 高风险 Agent 操作的人工确认；后台任务幂等键；入库任务状态与页面恢复；认证接口限流 |
| no-answer-swiftui | unanswerable | 0 | 0.00 | 0 | 0.00 | 0.00 | 高风险 Agent 操作的人工确认；入库任务状态与页面恢复；Redis 支持多实例任务和 SSE；LangGraph 有界 Agent 循环 |
| no-answer-prometheus | unanswerable | 0 | 0.00 | 0 | 0.00 | 0.00 | 上下文 Token 预算；认证接口限流；向量数据库的适用场景；ORM 的 N+1 查询问题 |
| no-answer-pkce | unanswerable | 0 | 0.00 | 0 | 0.00 | 0.00 | JWT Cookie 与 CSRF 防护；访问令牌与刷新令牌；认证接口限流；接口幂等与重复请求 |
| no-answer-gradient-boosting | unanswerable | 0 | 0.00 | 0 | 0.00 | 0.00 | 模型 temperature 参数；Embedding 与关键词混合检索；LangGraph 有界 Agent 循环；错题本记录与评分 |
| no-answer-webassembly | unanswerable | 0 | 0.00 | 0 | 0.00 | 0.00 | WebSocket 双向通信；LangGraph 有界 Agent 循环；长文本与规划上下文隔离；切块重叠窗口 |
