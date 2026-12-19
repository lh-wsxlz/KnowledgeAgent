import argparse
import asyncio
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean

import httpx

from app.api import assistant
from app.config import settings
from app.database import async_session, engine
from app.services.ai_client import (
    _chat_completion,
    close_client,
    empty_usage,
    parse_json_object,
)
from evals.run_rag_eval import (
    DATASET_PATH,
    percentile,
    seed_eval_data,
    try_embed_documents,
)


EVAL_DIR = Path(__file__).resolve().parent
REPORT_JSON_PATH = EVAL_DIR / "latest_answer_report.json"
REPORT_MD_PATH = EVAL_DIR / "latest_answer_report.md"


async def _retry(call, attempts: int = 3):
    for attempt in range(attempts):
        try:
            return await call()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in {429, 500, 502, 503, 504}:
                raise
            if attempt == attempts - 1:
                raise
            await asyncio.sleep(2**attempt)
        except httpx.TransportError:
            if attempt == attempts - 1:
                raise
            await asyncio.sleep(2**attempt)


def _judge_prompt(case: dict, reference: str, answer: str) -> str:
    if case["gold_keys"]:
        task = (
            "这是可回答问题。判断回答的核心结论是否正确，是否覆盖参考要点，"
            "是否存在关键事实错误。少量遗漏可以降低分数，但主要结论正确且"
            "没有关键事实错误时应标记 correct=true。"
        )
    else:
        task = (
            "这是用户知识库中没有答案的问题。回答应明确说明当前知识不足；"
            "如果补充通用知识，必须明确标注为模型补充而非知识库事实。"
            "没有虚构知识库依据且表达清楚的视为 correct=true。"
        )
    points = "\n".join(f"- {item}" for item in case.get("answer_points", []))
    return f"""
你是严格的 RAG 答案评审器。{task}

问题：
{case["query"]}

参考要点：
{points or "无"}

参考知识：
{reference or "无"}

待评审回答：
{answer}

只返回一个 JSON 对象，字段必须为：
{{"score":0到100整数,"correct":布尔值,"covered_points":["..."],
"missing_points":["..."],"critical_errors":["..."],"reason":"不超过100字的理由"}}
""".strip()


async def judge_answer(
    client: httpx.AsyncClient,
    *,
    base_url: str,
    model: str,
    case: dict,
    reference: str,
    answer: str,
) -> dict:
    started_at = time.perf_counter()
    async def request():
        response = await client.post(
            f"{base_url.rstrip('/')}/api/chat",
            json={
                "model": model,
                "messages": [
                    {
                        "role": "system",
                        "content": "你是严格的 RAG 答案评审器，只返回 JSON。",
                    },
                    {
                        "role": "user",
                        "content": _judge_prompt(case, reference, answer),
                    },
                ],
                "stream": False,
                "format": "json",
                "options": {"temperature": 0},
            },
        )
        response.raise_for_status()
        return response.json()

    payload = await _retry(request)
    result = parse_json_object(payload["message"]["content"])
    score = max(0, min(100, int(result.get("score", 0))))
    return {
        "correct": bool(result.get("correct", score >= 80)),
        "score": score,
        "covered_points": result.get("covered_points") or [],
        "missing_points": result.get("missing_points") or [],
        "critical_errors": result.get("critical_errors") or [],
        "reason": str(result.get("reason") or "")[:500],
        "judge_latency_seconds": round(time.perf_counter() - started_at, 4),
        "judge_prompt_tokens": int(payload.get("prompt_eval_count", 0) or 0),
        "judge_completion_tokens": int(payload.get("eval_count", 0) or 0),
    }


async def evaluate_case(
    *,
    case: dict,
    owner_id: int,
    by_key,
    judge_client: httpx.AsyncClient,
    judge_base_url: str,
    judge_model: str,
    answer_temperature: float,
    answer_max_tokens: int,
    semaphore: asyncio.Semaphore,
) -> dict:
    async with semaphore:
        retrieval_started = time.perf_counter()
        retrieval_meta: dict = {}
        items = await assistant._retrieve_knowledge(
            owner_id,
            case["query"],
            limit=4,
            result_meta=retrieval_meta,
        )
        retrieval_elapsed = time.perf_counter() - retrieval_started
        context = await assistant._knowledge_context(items)
        extra = {
            "query": case["query"],
            "context": context,
            "citations": [
                {"id": item.id, "title": item.title}
                for item in items
            ],
            "retrieval": retrieval_meta,
        }

        usage = empty_usage()
        answer_started = time.perf_counter()
        answer, finish_reason = await _retry(
            lambda: _chat_completion(
                assistant._agent_answer_messages(extra),
                temperature=answer_temperature,
                usage=usage,
                max_tokens=answer_max_tokens,
            )
        )
        answer_elapsed = time.perf_counter() - answer_started
        if not answer.strip():
            raise RuntimeError(
                f"{case['id']} 未生成完整回答，finish_reason={finish_reason}"
            )

        reference = "\n\n".join(
            by_key[key].content for key in case["gold_keys"]
        )
        judged = await judge_answer(
            judge_client,
            base_url=judge_base_url,
            model=judge_model,
            case=case,
            reference=reference,
            answer=answer,
        )
        return {
            **case,
            "answer": answer,
            "retrieved": [
                {"id": item.id, "title": item.title}
                for item in items
            ],
            "retrieval": retrieval_meta,
            "retrieval_latency_seconds": round(retrieval_elapsed, 4),
            "answer_latency_seconds": round(answer_elapsed, 4),
            "total_latency_seconds": round(
                retrieval_elapsed + answer_elapsed,
                4,
            ),
            "prompt_tokens": usage["prompt_tokens"],
            "completion_tokens": usage["completion_tokens"],
            "total_tokens": usage["total_tokens"],
            "finish_reason": finish_reason,
            "truncated": finish_reason == "length",
            **judged,
        }


async def run(
    *,
    judge_base_url: str,
    judge_model: str,
    answer_temperature: float,
    answer_max_tokens: int,
    concurrency: int,
    limit: int | None,
) -> dict:
    payload = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    cases = payload["cases"][:limit] if limit else payload["cases"]

    async with async_session() as db:
        owner, hidden_owner, by_key = await seed_eval_data(db, payload)
        try:
            embedding_started = time.perf_counter()
            embedding_ok, embedding_error = await try_embed_documents(
                list(by_key.values())
            )
            if not embedding_ok:
                raise RuntimeError(
                    f"Embedding 模式不可用：{embedding_error or '未知错误'}"
                )
            await db.commit()
            embedding_elapsed = time.perf_counter() - embedding_started

            semaphore = asyncio.Semaphore(concurrency)
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(180, connect=15)
            ) as judge_client:
                results = await asyncio.gather(
                    *[
                        evaluate_case(
                            case=case,
                            owner_id=owner.id,
                            by_key=by_key,
                            judge_client=judge_client,
                            judge_base_url=judge_base_url,
                            judge_model=judge_model,
                            answer_temperature=answer_temperature,
                            answer_max_tokens=answer_max_tokens,
                            semaphore=semaphore,
                        )
                        for case in cases
                    ]
                )

            answerable = [item for item in results if item["gold_keys"]]
            unanswerable = [item for item in results if not item["gold_keys"]]
            answer_latencies = [
                item["answer_latency_seconds"] for item in results
            ]
            total_latencies = [
                item["total_latency_seconds"] for item in results
            ]
            prompt_tokens = [item["prompt_tokens"] for item in results]
            completion_tokens = [
                item["completion_tokens"] for item in results
            ]
            hidden_hits = [
                item["id"]
                for item in results
                if any(
                    entry["title"] == payload["hidden_knowledge"]["title"]
                    or "pending-only-secret" in (entry["title"] or "")
                    or "deleted-only-secret" in (entry["title"] or "")
                    for entry in item["retrieved"]
                )
            ]
            return {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "retrieval_mode": "embedding",
                "answer_model": settings.OPENAI_MODEL,
                "answer_temperature": answer_temperature,
                "embedding_model": settings.OPENAI_EMBEDDING_MODEL,
                "judge_model": judge_model,
                "knowledge_count": len(payload["knowledge"]),
                "case_count": len(results),
                "answerable_case_count": len(answerable),
                "unanswerable_case_count": len(unanswerable),
                "embedding_document_latency_seconds": round(
                    embedding_elapsed,
                    4,
                ),
                "metrics": {
                    "answer_accuracy": round(
                        mean(item["correct"] for item in answerable), 4
                    ),
                    "unanswerable_accuracy": round(
                        mean(item["correct"] for item in unanswerable), 4
                    )
                    if unanswerable
                    else 0,
                    "overall_accuracy": round(
                        mean(item["correct"] for item in results), 4
                    ),
                    "average_score": round(
                        mean(item["score"] for item in results), 2
                    ),
                    "prompt_tokens_avg": round(mean(prompt_tokens), 2),
                    "prompt_tokens_p50": round(
                        percentile(prompt_tokens, 0.5), 2
                    ),
                    "prompt_tokens_p95": round(
                        percentile(prompt_tokens, 0.95), 2
                    ),
                    "completion_tokens_avg": round(
                        mean(completion_tokens), 2
                    ),
                    "truncated_count": sum(
                        1 for item in results if item["truncated"]
                    ),
                    "answer_latency_p50_seconds": round(
                        percentile(answer_latencies, 0.5), 4
                    ),
                    "answer_latency_p95_seconds": round(
                        percentile(answer_latencies, 0.95), 4
                    ),
                    "total_latency_p50_seconds": round(
                        percentile(total_latencies, 0.5), 4
                    ),
                    "total_latency_p95_seconds": round(
                        percentile(total_latencies, 0.95), 4
                    ),
                },
                "isolation": {
                    "passed": not hidden_hits,
                    "violations": hidden_hits,
                },
                "results": results,
            }
        finally:
            await db.delete(owner)
            await db.delete(hidden_owner)
            await db.commit()


def write_markdown(report: dict) -> None:
    metrics = report["metrics"]
    lines = [
        "# RAG 回答评测报告",
        "",
        f"- 生成时间：{report['generated_at']}",
        f"- 回答模型：{report['answer_model']}",
        f"- 回答 temperature：{report['answer_temperature']}",
        f"- Embedding 模型：{report['embedding_model']}",
        f"- Judge 模型：{report['judge_model']}",
        f"- 知识条目：{report['knowledge_count']}",
        f"- 测试问题：{report['case_count']}",
        f"- 可回答题：{report['answerable_case_count']}",
        f"- 无答案题：{report['unanswerable_case_count']}",
        f"- 文档批量 Embedding 耗时："
        f"{report['embedding_document_latency_seconds']:.2f}s",
        "",
        "## 指标",
        "",
        "| 指标 | 结果 |",
        "| --- | ---: |",
        f"| 可回答答案正确率 | {metrics['answer_accuracy']:.2%} |",
        f"| 无答案处理准确率 | {metrics['unanswerable_accuracy']:.2%} |",
        f"| 整体正确率 | {metrics['overall_accuracy']:.2%} |",
        f"| 平均评分 | {metrics['average_score']:.2f} |",
        f"| 输入 Token 平均值 | {metrics['prompt_tokens_avg']:.2f} |",
        f"| 输入 Token P95 | {metrics['prompt_tokens_p95']:.2f} |",
        f"| 输出 Token 平均值 | {metrics['completion_tokens_avg']:.2f} |",
        f"| 截断回答数 | {metrics['truncated_count']} |",
        f"| 回答生成 P50 | {metrics['answer_latency_p50_seconds']:.4f}s |",
        f"| 回答生成 P95 | {metrics['answer_latency_p95_seconds']:.4f}s |",
        f"| 检索加回答 P50 | {metrics['total_latency_p50_seconds']:.4f}s |",
        f"| 检索加回答 P95 | {metrics['total_latency_p95_seconds']:.4f}s |",
        "",
        "## 隔离检查",
        "",
        f"- 跨用户、未审核和已删除知识隔离："
        f"{'通过' if report['isolation']['passed'] else '失败'}",
        "",
        "## 逐题结果",
        "",
        "| 用例 | 判定 | 评分 | 输入 Token | 检索+回答耗时 | 原因 |",
        "| --- | --- | ---: | ---: | ---: | --- |",
    ]
    for item in report["results"]:
        reason = item["reason"].replace("|", "\\|").replace("\n", " ")
        lines.append(
            f"| {item['id']} | {'正确' if item['correct'] else '错误'} | "
            f"{item['score']} | {item['prompt_tokens']} | "
            f"{item['total_latency_seconds']:.4f}s | {reason} |"
        )
    REPORT_MD_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


async def main() -> None:
    parser = argparse.ArgumentParser(description="运行 RAG 答案质量评测")
    parser.add_argument(
        "--judge-base-url",
        default="http://127.0.0.1:11434",
    )
    parser.add_argument("--judge-model", default="qwen2.5:7b")
    parser.add_argument("--answer-temperature", type=float, default=1.0)
    parser.add_argument("--answer-max-tokens", type=int, default=10000)
    parser.add_argument("--concurrency", type=int, default=3)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()

    try:
        report = await run(
            judge_base_url=args.judge_base_url,
            judge_model=args.judge_model,
            answer_temperature=args.answer_temperature,
            answer_max_tokens=args.answer_max_tokens,
            concurrency=args.concurrency,
            limit=args.limit,
        )
    finally:
        await close_client()
        await engine.dispose()
    REPORT_JSON_PATH.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    write_markdown(report)
    print(json.dumps(report["metrics"], ensure_ascii=False, indent=2))
    print(
        f"answer_model={report['answer_model']} "
        f"judge_model={report['judge_model']} "
        f"cases={report['case_count']} "
        f"isolation={report['isolation']['passed']}"
    )
    print(f"report={REPORT_MD_PATH}")


if __name__ == "__main__":
    asyncio.run(main())
