# RAG 检索测评

测试集会创建两个临时用户和一批临时知识，完成后自动清理，不读取现有用户数据。

## 数据集

`rag_cases.json` 包含：

- 60 条知识；
- 64 个可回答检索用例；
- 11 个无答案用例；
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

回答质量评测使用同一数据集，并额外记录模型 Token、回答耗时和
RAG 回答得分：

```powershell
python -m evals.run_rag_answer_eval --concurrency 4
```

当前回答评测使用 `kimi-k3.1-pro` 生成答案、本地 `qwen2.5:7b`
作为独立 Judge。该供应商要求回答调用使用 `temperature=1.0`。报告为：

- `latest_answer_report.json`
- `latest_answer_report.md`

## 当前指标

本次使用本地 Ollama 的 `qwen3-embedding:latest`（4096 维）：


```text
Hit@3:       100.00%
Recall@3:     95.18%
Precision@3:  33.85%
MRR@3:         0.9766
nDCG@3:        0.9481
Hit@4:       100.00%
Recall@4:     96.22%
Precision@4:  26.17%
MRR@4:         0.9766
nDCG@4:        0.9545
P50:           0.4142s
P95:           0.4389s
```

跨用户、未审核和已删除知识隔离检查通过。

回答评测结果：

```text
可回答答案正确率：100.00%（64/64）
无答案处理准确率：100.00%（11/11）
平均评分：92.37/100
回答阶段输入 Token 平均值：348.41
回答阶段输入 Token P95：367
回答阶段输出 Token 平均值：1801.55
检索 P95：0.4389s
检索加回答 P95：123.4989s
```


检索脚本只测试检索层。回答脚本使用独立模型 Judge；引用准确性、答案忠实性和人工复核仍是后续评测范围。
