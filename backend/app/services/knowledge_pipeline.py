import asyncio
import hashlib
import time
from collections import OrderedDict
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.database import async_session
from app.models.knowledge import (
    IngestJob,
    KnowledgeItem,
    KnowledgeType,
    Notification,
)
from app.models.users import utc_now
from app.services.ai_client import chat_json, embed_texts
from app.services.chunking import split_text
from app.services.events import publish
from app.services.files import extract_text


_background_tasks: set[asyncio.Task] = set()
_review_cache: OrderedDict[str, dict] = OrderedDict()
_review_cache_limit = 100


class IngestState(TypedDict, total=False):
    job_id: int
    user_id: int
    text: str
    chunks: list[str]
    draft_count: int


async def _update_job(
    job_id: int,
    *,
    status: str | None = None,
    stage: str | None = None,
    progress: int | None = None,
    error: str | None = None,
    message: str | None = None,
) -> None:
    async with async_session() as db:
        job = await db.get(IngestJob, job_id)
        if not job:
            return
        if status is not None:
            job.status = status
        if stage is not None:
            job.stage = stage
        if progress is not None:
            job.progress = progress
        if error is not None:
            job.error = error
        await db.commit()
    await publish(
        job_id,
        "progress",
        {
            "status": status or "processing",
            "stage": stage,
            "progress": progress,
            "message": message or stage or "处理中",
        },
    )


async def extract_node(state: IngestState) -> IngestState:
    await _update_job(
        state["job_id"],
        status="processing",
        stage="extracting",
        progress=8,
        message="正在提取文件文本，长 PDF 可能需要一些时间",
    )
    async with async_session() as db:
        job = await db.get(IngestJob, state["job_id"])
        if not job:
            raise RuntimeError("入库任务不存在")
        if job.stored_path:
            text = await extract_text(Path(job.stored_path))
        else:
            text = (job.input_text or "").strip()
    if not text:
        raise ValueError("没有提取到有效文本")
    return {"text": text}


async def chunk_node(state: IngestState) -> IngestState:
    chunks = split_text(state["text"])
    if not chunks:
        raise ValueError("文本切块结果为空")
    await _update_job(
        state["job_id"],
        stage="chunked",
        progress=18,
        message="文本提取完成，正在按语义段落切分",
    )
    await publish(
        state["job_id"],
        "chunks",
        {
            "count": len(chunks),
            "message": (
                f"已切成 {len(chunks)} 个知识片段，"
                f"原文字符数约 {len(state['text'])}"
            ),
        },
    )
    return {"chunks": chunks}


async def _get_or_create_type(db, user_id: int, name: str) -> KnowledgeType | None:
    normalized = name.strip()[:50]
    if not normalized:
        return None
    kind = await db.scalar(
        select(KnowledgeType).where(
            KnowledgeType.user_id == user_id,
            KnowledgeType.name == normalized,
        )
    )
    if kind:
        return kind
    kind = KnowledgeType(user_id=user_id, name=normalized, created_by_ai=True)
    db.add(kind)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        return await db.scalar(
            select(KnowledgeType).where(
                KnowledgeType.user_id == user_id,
                KnowledgeType.name == normalized,
            )
        )
    return kind


def _review_cache_key(title_hint: str, instruction: str, chunk: str) -> str:
    value = f"{settings.OPENAI_MODEL}\n{title_hint}\n{instruction}\n{chunk}"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


async def _review_chunk(
    index: int,
    total: int,
    chunk: str,
    title_hint: str,
    instruction: str,
    job_id: int,
    semaphore: asyncio.Semaphore,
) -> tuple[int, str, dict, float, bool]:
    await publish(
        job_id,
        "progress",
        {
            "status": "processing",
            "stage": "reviewing",
            "progress": 20,
            "message": (
                f"AI 开始审核第 {index + 1}/{total} 段"
                f"（约 {len(chunk)} 字）：{chunk[:70].replace(chr(10), ' ')}…"
            ),
        },
    )
    cache_key = _review_cache_key(title_hint, instruction, chunk)
    started_at = time.perf_counter()
    cached = _review_cache.get(cache_key)
    if cached is not None:
        _review_cache.move_to_end(cache_key)
        return index, chunk, cached, 0.0, True

    async with semaphore:
        cached = _review_cache.get(cache_key)
        if cached is not None:
            _review_cache.move_to_end(cache_key)
            return index, chunk, cached, 0.0, True

        result = await chat_json(
            system=(
                "你是知识审核编辑。检查文本中的事实错误、逻辑矛盾、重复和不合理表达，"
                "并整理成独立、可检索的知识条目。只返回 JSON 对象，字段为："
                '{"title":"简洁标题","content":"修正后的内容",'
                '"type":"知识类型","issues":[{"kind":"错误/建议","message":"说明"}]}。'
                "issues 最多 5 条，每条不超过 50 字；不要复述输入全文，不要编造事实。"
            ),
            user=(
                f"用户标题提示：{title_hint}\n"
                f"用户的整理要求：{instruction}\n"
                f"待审核文本：\n{chunk}"
            ),
        )
        _review_cache[cache_key] = result
        _review_cache.move_to_end(cache_key)
        while len(_review_cache) > _review_cache_limit:
            _review_cache.popitem(last=False)
    return index, chunk, result, time.perf_counter() - started_at, False


async def review_node(state: IngestState) -> IngestState:
    count = 0
    async with async_session() as db:
        job = await db.get(IngestJob, state["job_id"])
        if not job:
            raise RuntimeError("入库任务不存在")
        title_hint = job.title_hint or "未提供，请生成"
        instruction = job.instruction or "按通俗、准确、结构清晰的方式整理"
        category_id = job.category_id

    total = len(state["chunks"])
    await _update_job(
        state["job_id"],
        stage="reviewing",
        progress=20,
        message=(
            f"开始并发审核 {total} 个片段，"
            f"最多同时调用 {min(settings.AI_REVIEW_CONCURRENCY, total)} 个模型请求"
        ),
    )
    semaphore = asyncio.Semaphore(settings.AI_REVIEW_CONCURRENCY)
    tasks = [
        asyncio.create_task(
            _review_chunk(
                index,
                total,
                chunk,
                title_hint,
                instruction,
                state["job_id"],
                semaphore,
            )
        )
        for index, chunk in enumerate(state["chunks"])
    ]

    completed = 0
    try:
        for future in asyncio.as_completed(tasks):
            index, chunk, result, elapsed, cached = await future
            completed += 1
            content = str(result.get("content") or chunk).strip()
            title = str(result.get("title") or f"知识片段 {index + 1}").strip()[:255]
            type_name = str(result.get("type") or "").strip()
            issues = (
                result.get("issues")
                if isinstance(result.get("issues"), list)
                else []
            )

            async with async_session() as db:
                kind = await _get_or_create_type(db, state["user_id"], type_name)
                db.add(
                    KnowledgeItem(
                        user_id=state["user_id"],
                        source_job_id=state["job_id"],
                        category_id=category_id,
                        type_id=kind.id if kind else None,
                        title=title,
                        content=content,
                        status="pending_review",
                        ai_notes=issues,
                    )
                )
                await db.commit()

            count += 1
            progress = 20 + int((completed / total) * 70)
            timing = (
                "缓存命中，未消耗模型 Token"
                if cached
                else f"模型耗时 {elapsed:.1f} 秒"
            )
            await _update_job(
                state["job_id"],
                stage="reviewing",
                progress=progress,
                message=(
                    f"第 {index + 1}/{total} 段整理完成：{title}"
                    f"（{timing}，{len(issues)} 条审核提示）"
                ),
            )
            await publish(
                state["job_id"],
                "draft",
                {
                    "index": count,
                    "total": total,
                    "title": title,
                    "issues": len(issues),
                    "cached": cached,
                    "elapsed_seconds": round(elapsed, 2),
                    "message": (
                        f"第 {index + 1}/{total} 段整理完成：{title}"
                        f"（{timing}，{len(issues)} 条审核提示）"
                    ),
                },
            )
    except Exception:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise

    return {"draft_count": count}


async def finish_node(state: IngestState) -> IngestState:
    async with async_session() as db:
        job = await db.get(IngestJob, state["job_id"])
        if not job:
            return state
        job.status = "pending_review"
        job.stage = "pending_review"
        job.progress = 100
        job.draft_count = state.get("draft_count", 0)
        job.completed_at = utc_now()
        db.add(
            Notification(
                user_id=state["user_id"],
                kind="knowledge_review",
                title="知识审核已完成",
                message=f"生成了 {job.draft_count} 个知识片段，请审核后入库。",
                related_id=job.id,
            )
        )
        await db.commit()
    await publish(
        state["job_id"],
        "completed",
        {
            "status": "pending_review",
            "draft_count": state.get("draft_count", 0),
            "progress": 100,
            "stage": "pending_review",
            "message": f"已生成 {state.get('draft_count', 0)} 个知识草稿，等待你整批审核",
        },
    )
    return state


builder = StateGraph(IngestState)
builder.add_node("extract", extract_node)
builder.add_node("chunk", chunk_node)
builder.add_node("review", review_node)
builder.add_node("finish", finish_node)
builder.add_edge(START, "extract")
builder.add_edge("extract", "chunk")
builder.add_edge("chunk", "review")
builder.add_edge("review", "finish")
builder.add_edge("finish", END)
ingest_graph = builder.compile()


async def run_ingest_job(job_id: int, user_id: int) -> None:
    try:
        await ingest_graph.ainvoke({"job_id": job_id, "user_id": user_id})
    except Exception as exc:
        message = str(exc)[:1000]
        await _update_job(
            job_id,
            status="failed",
            stage="failed",
            error=message,
        )
        async with async_session() as db:
            db.add(
                Notification(
                    user_id=user_id,
                    kind="knowledge_failed",
                    title="知识处理失败",
                    message=message,
                    related_id=job_id,
                )
            )
            await db.commit()
        await publish(job_id, "failed", {"message": message})


async def run_revision_job(
    job_id: int,
    user_id: int,
    instruction: str,
    knowledge_ids: list[int] | None,
) -> None:
    try:
        await _update_job(
            job_id,
            status="revising",
            stage="ai_revision",
            progress=5,
            error="",
            message="AI 正在读取待修改草稿并准备应用你的要求",
        )
        async with async_session() as db:
            statement = select(KnowledgeItem).where(
                KnowledgeItem.user_id == user_id,
                KnowledgeItem.source_job_id == job_id,
                KnowledgeItem.status == "pending_review",
            )
            if knowledge_ids:
                statement = statement.where(KnowledgeItem.id.in_(knowledge_ids))
            items = list((await db.scalars(statement)).all())

        for index, item in enumerate(items):
            result = await chat_json(
                system=(
                    "你是知识编辑。按用户要求修改一条知识，只返回 JSON："
                    '{"title":"标题","content":"内容","type":"类型",'
                    '"issues":[{"kind":"建议","message":"说明"}]}'
                ),
                user=(
                    f"修改要求：{instruction}\n"
                    f"原标题：{item.title}\n原内容：{item.content}"
                ),
            )
            async with async_session() as db:
                current = await db.get(KnowledgeItem, item.id)
                if not current:
                    continue
                current.title = str(result.get("title") or current.title)[:255]
                current.content = str(result.get("content") or current.content)
                issues = result.get("issues")
                current.ai_notes = issues if isinstance(issues, list) else current.ai_notes
                kind = await _get_or_create_type(
                    db,
                    user_id,
                    str(result.get("type") or ""),
                )
                if kind:
                    current.type_id = kind.id
                await db.commit()
            await _update_job(
                job_id,
                status="revising",
                stage=f"revising {index + 1}/{len(items)}",
                progress=5 + int(((index + 1) / max(1, len(items))) * 90),
                message=f"AI 正在修改第 {index + 1}/{len(items)} 条：{item.title}",
            )

        async with async_session() as db:
            job = await db.get(IngestJob, job_id)
            if job:
                job.status = "pending_review"
                job.stage = "pending_review"
                job.progress = 100
                job.completed_at = utc_now()
            db.add(
                Notification(
                    user_id=user_id,
                    kind="knowledge_review",
                    title="AI 修改完成",
                    message="知识草稿已按你的要求更新，请继续审核。",
                    related_id=job_id,
                )
            )
            await db.commit()
        await publish(
            job_id,
            "completed",
            {
                "status": "pending_review",
                "progress": 100,
                "stage": "pending_review",
                "message": "AI 修改完成，请继续审核",
            },
        )
    except Exception as exc:
        await run_ingest_job_failure(job_id, user_id, str(exc))


async def run_ingest_job_failure(job_id: int, user_id: int, error: str) -> None:
    message = error[:1000]
    await _update_job(
        job_id,
        status="failed",
        stage="failed",
        error=message,
        message=f"处理失败：{message}",
    )
    async with async_session() as db:
        db.add(
            Notification(
                user_id=user_id,
                kind="knowledge_failed",
                title="知识处理失败",
                message=message,
                related_id=job_id,
            )
        )
        await db.commit()
    await publish(job_id, "failed", {"message": f"处理失败：{message}"})


async def embed_knowledge_items(item_ids: list[int], user_id: int) -> None:
    async with async_session() as db:
        items = list(
            (
                await db.scalars(
                    select(KnowledgeItem).where(
                        KnowledgeItem.id.in_(item_ids),
                        KnowledgeItem.user_id == user_id,
                    )
                )
            ).all()
        )
    try:
        vectors = await embed_texts(
            [f"{item.title}\n{item.content}" for item in items]
        )
    except Exception:
        return

    async with async_session() as db:
        for item, vector in zip(items, vectors, strict=False):
            current = await db.get(KnowledgeItem, item.id)
            if current:
                current.embedding = vector
        await db.commit()


def start_background(coro) -> None:
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
