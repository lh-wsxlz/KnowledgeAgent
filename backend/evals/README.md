# RAG 检索测评

测试集会创建两个临时用户和一批临时知识，完成后自动清理，不读取现有用户数据。

## 数据集

`rag_cases.json` 包含：

- 18 条知识；
- 21 个可回答检索用例；
- 2 个无答案用例；
- 直接问法、改写问法、多知识点问题和用户隔离检查；
- 每个用例的 `answer_points`，供后续回答质量测评使用。

## 运行

```powershell
cd backend
python -m evals.run_rag_eval --mode auto
```

模式：

- `auto`：优先使用 Embedding，失败时自动测试关键词降级链路；
- `embedding`：只允许 Embedding 模式，接口不可用时直接失败；
- `keyword`：强制测试关键词降级模式，不产生 Embedding 调用。

报告：

- `latest_report.json`
- `latest_report.md`

## 当前指标

当前模型服务没有实现 `/embeddings`，因此最近一次测评运行的是关键词降级链路。

```text
Hit@4:       100.00%
Recall@4:     96.83%
Precision@4:  27.38%
MRR:           0.9444
nDCG@4:        0.9333
P50:           0.0067s
P95:           0.0143s
```

跨用户、未审核和已删除知识隔离检查通过。

`Precision@4` 较低是因为所有问题都会固定返回 Top-4，当前检索层没有相关度阈值。后续接入可用 Embedding 服务后，可以比较两种模式的真实召回差异，并增加相关度截断。

本测评当前只测试检索层。回答忠实性、引用正确率和答案要点覆盖率需要继续接入 Ragas、DeepEval 或人工评分。
