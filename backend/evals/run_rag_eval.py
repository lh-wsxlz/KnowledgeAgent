import argparse
import asyncio
import json
import math
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
from unittest.mock import patch

from app.api import assistant
from app.database import async_session, engine
from app.models.knowledge import KnowledgeItem
from app.models.users import User, utc_now
from app.services.ai_client import close_client, embed_texts


EVAL_DIR = Path(__file__).resolve().parent
DATASET_PATH = EVAL_DIR / "rag_cases.json"
REPORT_JSON_PATH = EVAL_DIR / "latest_report.json"
REPORT_MD_PATH = EVAL_DIR / "latest_report.md"


def percentile(values: list[float], ratio: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, math.ceil(len(ordered) * ratio) - 1)
    return ordered[max(index, 0)]


def score_case(
    gold_ids: list[int],
    retrieved_ids: list[int],
) -> dict[str, float]:
    gold = set(gold_ids)
    retrieved = set(retrieved_ids)
    intersection = gold & retrieved
    first_rank = next(
        (
            index + 1
            for index, item_id in enumerate(retrieved_ids)
            if item_id in gold
        ),
        None,
    )
    dcg = sum(
        1 / math.log2(index + 2)
        for index, item_id in enumerate(retrieved_ids)
        if item_id in gold
    )
    ideal = sum(1 / math.log2(index + 2) for index in range(len(gold)))
    return {
        "hit": float(bool(intersection)),
        "recall": len(intersection) / len(gold) if gold else 0.0,
        "precision": len(intersection) / len(retrieved_ids) if retrieved_ids else 0.0,
        "mrr": 1 / first_rank if first_rank else 0.0,
        "ndcg": dcg / ideal if ideal else 0.0,
    }


async def try_embed_documents(
    items: list[KnowledgeItem],
) -> tuple[bool, str | None]:
    try:
        vectors = await embed_texts(
            [f"{item.title or ''}\n{item.content}" for item in items]
        )
    except Exception as exc:
        return False, str(exc)[:500]
    for item, vector in zip(items, vectors, strict=True):
        item.embedding = vector
    return True, None


async def seed_eval_data(
    db,
    payload: dict,
) -> tuple[User, User, dict[str, KnowledgeItem]]:
    suffix = uuid.uuid4().hex[:10]
    owner = User(
        username=f"rag_eval_{suffix}",
        email=f"rag_eval_{suffix}@example.com",
        password_hash="temporary",
        email_verified=True,
    )
    hidden_owner = User(
        username=f"rag_eval_hidden_{suffix}",
        email=f"rag_eval_hidden_{suffix}@example.com",
        password_hash="temporary",
        email_verified=True,
    )
    db.add_all([owner, hidden_owner])
    await db.flush()

    by_key: dict[str, KnowledgeItem] = {}
    for entry in payload["knowledge"]:
        item = KnowledgeItem(
            user_id=owner.id,
            title=entry["title"],
            content=entry["content"],
            content_format="note",
            status="approved",
        )
        db.add(item)
        by_key[entry["key"]] = item
    hidden = payload["hidden_knowledge"]
    db.add(
        KnowledgeItem(
            user_id=hidden_owner.id,
            title=hidden["title"],
            content=hidden["content"],
            content_format="note",
            status="approved",
        )
    )
    db.add(
        KnowledgeItem(
            user_id=owner.id,
            title="未审核的机密内容",
            content="pending-only-secret 不应被检索。",
            status="pending_review",
        )
    )
    db.add(
        KnowledgeItem(
            user_id=owner.id,
            title="已删除的机密内容",
            content="deleted-only-secret 不应被检索。",
            status="approved",
            deleted_at=utc_now(),
        )
    )
    await db.commit()
    for item in by_key.values():
        await db.refresh(item)
    return owner, hidden_owner, by_key


async def run(mode: str) -> dict:
    payload = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    async with async_session() as db:
        owner, hidden_owner, by_key = await seed_eval_data(db, payload)
        try:
            embedding_ok = False
            embedding_error = None
            if mode != "keyword":
                embedding_ok, embedding_error = await try_embed_documents(
                    list(by_key.values())
                )
                if embedding_ok:
                    await db.commit()
                elif mode == "embedding":
                    raise RuntimeError(
                        f"Embedding 模式不可用：{embedding_error or 'unknown error'}"
                    )

            actual_mode = "embedding" if embedding_ok else "keyword_fallback"
            results = []

            async def execute_cases():
                for case in payload["cases"]:
                    started_at = time.perf_counter()
                    retrieval_meta: dict = {}
                    if actual_mode == "embedding":
                        items = await assistant._retrieve_knowledge(
                            owner.id,
                            case["query"],
                            limit=4,
                            result_meta=retrieval_meta,
                        )
                    else:
                        async def unavailable_embedding(_texts):
                            raise RuntimeError(
                                "Embedding disabled by RAG evaluation"
                            )

                        with patch.object(
                            assistant,
                            "embed_texts",
                            new=unavailable_embedding,
                        ):
                            items = await assistant._retrieve_knowledge(
                                owner.id,
                                case["query"],
                                limit=4,
                                result_meta=retrieval_meta,
                            )
                    elapsed = time.perf_counter() - started_at
                    gold_ids = [
                        by_key[key].id for key in case["gold_keys"]
                    ]
                    retrieved_ids = [item.id for item in items]
                    scores_at_3 = score_case(gold_ids, retrieved_ids[:3])
                    scores_at_4 = score_case(gold_ids, retrieved_ids[:4])
                    results.append(
                        {
                            **case,
                            "gold_ids": gold_ids,
                            "retrieved": [
                                {"id": item.id, "title": item.title}
                                for item in items
                            ],
                            "retrieved_ids": retrieved_ids,
                            "latency_seconds": round(elapsed, 4),
                            "retrieval": retrieval_meta,
                            "hit_at_3": scores_at_3["hit"],
                            "recall_at_3": scores_at_3["recall"],
                            "precision_at_3": scores_at_3["precision"],
                            "mrr_at_3": scores_at_3["mrr"],
                            "ndcg_at_3": scores_at_3["ndcg"],
                            **scores_at_4,
                        }
                    )

            if actual_mode == "embedding":
                await execute_cases()
            else:
                await execute_cases()

            answerable = [item for item in results if item["gold_ids"]]
            unanswerable = [item for item in results if not item["gold_ids"]]
            hidden_hits = [
                item
                for item in results
                if any(
                    retrieved["title"] == payload["hidden_knowledge"]["title"]
                    or "pending-only-secret" in (retrieved["title"] or "")
                    or "deleted-only-secret" in (retrieved["title"] or "")
                    for retrieved in item["retrieved"]
                )
            ]
            latencies = [item["latency_seconds"] for item in results]
            return {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "mode_requested": mode,
                "mode_actual": actual_mode,
                "embedding_error": embedding_error,
                "knowledge_count": len(payload["knowledge"]),
                "case_count": len(results),
                "answerable_case_count": len(answerable),
                "metrics": {
                    "hit_at_3": round(
                        mean(item["hit_at_3"] for item in answerable), 4
                    )
                    if answerable
                    else 0,
                    "recall_at_3": round(
                        mean(item["recall_at_3"] for item in answerable), 4
                    )
                    if answerable
                    else 0,
                    "precision_at_3": round(
                        mean(item["precision_at_3"] for item in answerable), 4
                    )
                    if answerable
                    else 0,
                    "ndcg_at_3": round(
                        mean(item["ndcg_at_3"] for item in answerable), 4
                    )
                    if answerable
                    else 0,
                    "mrr_at_3": round(
                        mean(item["mrr_at_3"] for item in answerable), 4
                    )
                    if answerable
                    else 0,
                    "hit_at_4": round(mean(item["hit"] for item in answerable), 4)
                    if answerable
                    else 0,
                    "recall_at_4": round(
                        mean(item["recall"] for item in answerable), 4
                    )
                    if answerable
                    else 0,
                    "precision_at_4": round(
                        mean(item["precision"] for item in answerable), 4
                    )
                    if answerable
                    else 0,
                    "mrr_at_4": round(
                        mean(item["mrr"] for item in answerable), 4
                    )
                    if answerable
                    else 0,
                    "ndcg_at_4": round(
                        mean(item["ndcg"] for item in answerable), 4
                    )
                    if answerable
                    else 0,
                    "latency_p50_seconds": round(percentile(latencies, 0.5), 4),
                    "latency_p95_seconds": round(percentile(latencies, 0.95), 4),
                },
                "isolation": {
                    "passed": not hidden_hits,
                    "violations": [item["id"] for item in hidden_hits],
                },
                "unanswerable": {
                    "returned_items": sum(bool(item["retrieved"]) for item in unanswerable),
                    "case_count": len(unanswerable),
                    "note": "当前检索层没有相关度阈值，因此无答案问题仍会返回 Top-K 候选。",
                },
                "tag_breakdown": {
                    tag: {
                        "count": count,
                        "hit_at_3": round(
                            mean(
                                item["hit_at_3"]
                                for item in answerable
                                if tag in item["tags"]
                            ),
                            4,
                        ),
                        "hit_at_4": round(
                            mean(
                                item["hit"]
                                for item in answerable
                                if tag in item["tags"]
                            ),
                            4,
                        ),
                    }
                    for tag, count in Counter(
                        tag
                        for item in answerable
                        for tag in item["tags"]
                    ).items()
                },
                "results": results,
                "owner_user_id": owner.id,
                "hidden_user_id": hidden_owner.id,
            }
        finally:
            await db.delete(owner)
            await db.delete(hidden_owner)
            await db.commit()


def write_markdown(report: dict) -> None:
    metrics = report["metrics"]
    lines = [
        "# RAG 检索测评报告",
        "",
        f"- 生成时间：{report['generated_at']}",
        f"- 请求模式：{report['mode_requested']}",
        f"- 实际模式：{report['mode_actual']}",
        f"- 知识条目：{report['knowledge_count']}",
        f"- 测试问题：{report['case_count']}",
        f"- 可回答题：{report['answerable_case_count']}",
        f"- Embedding 错误：{report['embedding_error'] or '无'}",
        "",
        "## 指标",
        "",
        "| 指标 | 结果 |",
        "| --- | ---: |",
        f"| Hit@3 | {metrics['hit_at_3']:.2%} |",
        f"| Recall@3 | {metrics['recall_at_3']:.2%} |",
        f"| Precision@3 | {metrics['precision_at_3']:.2%} |",
        f"| MRR@3 | {metrics['mrr_at_3']:.4f} |",
        f"| nDCG@3 | {metrics['ndcg_at_3']:.4f} |",
        f"| Hit@4 | {metrics['hit_at_4']:.2%} |",
        f"| Recall@4 | {metrics['recall_at_4']:.2%} |",
        f"| Precision@4 | {metrics['precision_at_4']:.2%} |",
        f"| MRR@4 | {metrics['mrr_at_4']:.4f} |",
        f"| nDCG@4 | {metrics['ndcg_at_4']:.4f} |",
        f"| P50 延迟 | {metrics['latency_p50_seconds']:.4f}s |",
        f"| P95 延迟 | {metrics['latency_p95_seconds']:.4f}s |",
        "",
        "## 隔离检查",
        "",
        f"- 跨用户、未审核、已删除知识隔离：{'通过' if report['isolation']['passed'] else '失败'}",
        "",
        "## 逐题结果",
        "",
        "| 用例 | 标签 | Hit@3 | Recall@3 | Hit@4 | Recall@4 | MRR | 检索结果 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for item in report["results"]:
        titles = "；".join(
            entry["title"] or f"知识 {entry['id']}"
            for entry in item["retrieved"]
        )
        lines.append(
            f"| {item['id']} | {', '.join(item['tags'])} | "
            f"{item['hit_at_3']:.0f} | {item['recall_at_3']:.2f} | "
            f"{item['hit']:.0f} | {item['recall']:.2f} | "
            f"{item['mrr']:.2f} | {titles} |"
        )
    REPORT_MD_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


async def main() -> None:
    parser = argparse.ArgumentParser(description="运行 RAG 检索测评")
    parser.add_argument(
        "--mode",
        choices=("auto", "embedding", "keyword"),
        default="auto",
        help="auto 优先真实 Embedding，不可用时自动降级",
    )
    args = parser.parse_args()
    report = await run(args.mode)
    REPORT_JSON_PATH.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    write_markdown(report)
    print(json.dumps(report["metrics"], ensure_ascii=False, indent=2))
    print(f"mode={report['mode_actual']} isolation={report['isolation']['passed']}")
    print(f"report={REPORT_MD_PATH}")
    await close_client()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
