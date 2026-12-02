# RAG 检索测评报告

- 生成时间：2026-12-02T05:25:02.599925+00:00
- 请求模式：auto
- 实际模式：keyword_fallback
- 知识条目：18
- 测试问题：23
- 可回答题：21
- Embedding 错误：Client error '404 Not Found' for url 'https://ws-13a0yao6265rtqe9.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/embeddings'
For more information check: https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/404

## 指标

| 指标 | 结果 |
| --- | ---: |
| Hit@4 | 100.00% |
| Recall@4 | 96.83% |
| Precision@4 | 27.38% |
| MRR | 0.9444 |
| nDCG@4 | 0.9333 |
| P50 延迟 | 0.0067s |
| P95 延迟 | 0.0143s |

## 隔离检查

- 跨用户、未审核、已删除知识隔离：通过

## 逐题结果

| 用例 | 标签 | Hit@4 | Recall@4 | MRR | 检索结果 |
| --- | --- | ---: | ---: | ---: | --- |
| direct-mvcc | direct, mysql | 1 | 1.00 | 1.00 | MySQL MVCC 如何实现一致性读；向量数据库的适用场景；Redis 支持多实例任务和 SSE；JWT Cookie 与 CSRF 防护 |
| paraphrase-mvcc | paraphrase, mysql | 1 | 1.00 | 1.00 | MySQL MVCC 如何实现一致性读；Redis 支持多实例任务和 SSE；Agent 工具权限分级；联合索引的最左前缀原则 |
| direct-left-prefix | direct, mysql | 1 | 1.00 | 1.00 | 联合索引的最左前缀原则；知识库用户隔离；Embedding 与关键词混合检索；MySQL MVCC 如何实现一致性读 |
| paraphrase-left-prefix | paraphrase, mysql | 1 | 1.00 | 1.00 | 联合索引的最左前缀原则；Embedding 与关键词混合检索；结构感知 RAG 切块；知识库用户隔离 |
| direct-chunking | direct, rag | 1 | 1.00 | 1.00 | 结构感知 RAG 切块；Embedding 与关键词混合检索；长对话上下文压缩；PDF 与 DOCX 文本提取 |
| direct-agent-loop | direct, agent | 1 | 1.00 | 1.00 | LangGraph 有界 Agent 循环；异步 SQLAlchemy 与 aiomysql；MySQL MVCC 如何实现一致性读；向量数据库的适用场景 |
| direct-hitl | direct, agent, safety | 1 | 1.00 | 1.00 | 高风险 Agent 操作的人工确认；知识库用户隔离；知识草稿批量审核；向量数据库的适用场景 |
| paraphrase-hitl | paraphrase, agent, safety | 1 | 1.00 | 1.00 | 高风险 Agent 操作的人工确认；知识草稿批量审核；Agent 工具权限分级；向量数据库的适用场景 |
| direct-redis-sse | direct, infrastructure | 1 | 1.00 | 1.00 | Redis 支持多实例任务和 SSE；MySQL MVCC 如何实现一致性读；向量数据库的适用场景；知识库用户隔离 |
| direct-vector-db | direct, rag | 1 | 1.00 | 1.00 | 向量数据库的适用场景；高风险 Agent 操作的人工确认；MySQL MVCC 如何实现一致性读；知识库用户隔离 |
| direct-auth | direct, security | 1 | 1.00 | 1.00 | JWT Cookie 与 CSRF 防护；MySQL MVCC 如何实现一致性读；高风险 Agent 操作的人工确认；异步 SQLAlchemy 与 aiomysql |
| direct-async-db | direct, backend | 1 | 1.00 | 1.00 | 异步 SQLAlchemy 与 aiomysql；向量数据库的适用场景；JWT Cookie 与 CSRF 防护；MySQL MVCC 如何实现一致性读 |
| direct-file-parse | direct, ingestion | 1 | 1.00 | 1.00 | PDF 与 DOCX 文本提取；JWT Cookie 与 CSRF 防护；向量数据库的适用场景；MySQL MVCC 如何实现一致性读 |
| paraphrase-context | paraphrase, agent | 1 | 1.00 | 0.50 | 长文本与规划上下文隔离；长对话上下文压缩；MySQL MVCC 如何实现一致性读；高风险 Agent 操作的人工确认 |
| direct-isolation | direct, security | 1 | 1.00 | 1.00 | 知识库用户隔离；高风险 Agent 操作的人工确认；Embedding 与关键词混合检索；向量数据库的适用场景 |
| paraphrase-isolation | paraphrase, security | 1 | 1.00 | 1.00 | 知识库用户隔离；高风险 Agent 操作的人工确认；向量数据库的适用场景；Embedding 与关键词混合检索 |
| direct-fallback | direct, fallback | 1 | 1.00 | 0.33 | 高风险 Agent 操作的人工确认；向量数据库的适用场景；Embedding 与关键词混合检索；长文本与规划上下文隔离 |
| direct-task-recovery | direct, reliability | 1 | 1.00 | 1.00 | 入库任务状态与页面恢复；错题本记录与评分；Redis 支持多实例任务和 SSE；知识草稿批量审核 |
| direct-prompt-injection | direct, agent, safety | 1 | 1.00 | 1.00 | 长文本与规划上下文隔离；Agent 工具权限分级；LangGraph 有界 Agent 循环；向量数据库的适用场景 |
| multi-security-context | multi, agent | 1 | 1.00 | 1.00 | 长文本与规划上下文隔离；长对话上下文压缩；Agent 工具权限分级；MySQL MVCC 如何实现一致性读 |
| multi-reliable-site | multi, infrastructure | 1 | 0.33 | 1.00 | 知识库用户隔离；知识草稿批量审核；向量数据库的适用场景；高风险 Agent 操作的人工确认 |
| no-answer-kubernetes | unanswerable | 0 | 0.00 | 0.00 | 向量数据库的适用场景；JWT Cookie 与 CSRF 防护；长文本与规划上下文隔离；MySQL MVCC 如何实现一致性读 |
| no-answer-react | unanswerable | 0 | 0.00 | 0.00 | MySQL MVCC 如何实现一致性读；JWT Cookie 与 CSRF 防护；向量数据库的适用场景；高风险 Agent 操作的人工确认 |
