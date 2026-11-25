import asyncio
import hashlib
import json
import time
from collections import OrderedDict
from pathlib import Path
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import delete, select

from app.config import settings
from app.database import async_session
from app.models.knowledge import (
    IngestJob,
    IngestJobEvent,
    KnowledgeEntryTag,
    KnowledgeItem,
    KnowledgeTag,
    KnowledgeType,
    Notification,
)
from app.models.users import utc_now
from app.services.ai_client import AIJSONError, chat_json, embed_texts, empty_usage
from app.services.chunking import split_text
from app.services.events import publish
from app.services.files import extract_text
from app.services.job_state import KnowledgeJobState
from app.services.taxonomy import (
    MAX_TYPE_DEPTH,
    ensure_type_path,
    get_owned_type,
    list_child_types,
    list_root_types,
    normalize_text,
    normalize_type_name,
    type_option,
)


_background_tasks: set[asyncio.Task] = set()
_review_cache: OrderedDict[str, dict] = OrderedDict()
_review_cache_limit = 100


class IngestState(TypedDict, total=False):
    job_id: int
    user_id: int
    text: str
    chunks: list[str]
    draft_count: int


async def recover_interrupted_jobs() -> int:
    """进程重启后，旧协程已经不存在，将遗留的活动任务标记为失败。"""
    async with async_session() as db:
        jobs = list(
            (
                await db.scalars(
                    select(IngestJob).where(
                        IngestJob.status.in_(["queued", "processing", "revising"])
                    )
                )
            ).all()
        )
        if not jobs:
            return 0

        completed_at = utc_now()
        for job in jobs:
            message = "后端服务重启，原有后台处理任务已中断，请重新提交。"
            job.status = "failed"
            job.stage = "interrupted"
            job.error = message
            job.completed_at = completed_at
            db.add(
                IngestJobEvent(
                    job_id=job.id,
                    event="failed",
                    message=message,
                    data={
                        "status": "failed",
                        "stage": "interrupted",
                        "progress": job.progress,
                        "message": message,
                    },
                )
            )
            db.add(
                Notification(
                    user_id=job.user_id,
                    kind="knowledge_failed",
                    title="知识处理因服务重启中断",
                    message=message,
                    related_id=job.id,
                )
            )
        await db.commit()
        return len(jobs)


async def _update_job(
    job_id: int,
    *,
    status: str | None = None,
    stage: str | None = None,
    progress: int | None = None,
    error: str | None = None,
    message: str | None = None,
) -> None:
    await KnowledgeJobState(job_id).update(
        status=status,
        stage=stage,
        progress=progress,
        error=error,
        message=message,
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


def _review_cache_key(
    title_hint: str,
    tags_hint: list[str],
    instruction: str,
    taxonomy_snapshot: str,
    chunk: str,
) -> str:
    value = (
        f"{settings.OPENAI_MODEL}\n{title_hint}\n"
        f"{json.dumps(tags_hint, ensure_ascii=False)}\n"
        f"{instruction}\n{taxonomy_snapshot}\n{chunk}"
    )
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _unique_strings(values: object, limit: int = 20) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    if not isinstance(values, list):
        return result
    for value in values:
        text = str(value).strip()
        normalized = normalize_text(text)
        if normalized and normalized not in seen:
            seen.add(normalized)
            result.append(text)
        if len(result) >= limit:
            break
    return result


def _usage_text(usage: dict[str, int]) -> str:
    calls = int(usage.get("calls", 0))
    if not calls:
        return "未调用模型"
    total = int(usage.get("total_tokens", 0))
    if not total:
        return f"{calls} 次调用，接口未返回 token"
    return (
        f"{calls} 次调用，输入 {usage.get('prompt_tokens', 0)} / "
        f"输出 {usage.get('completion_tokens', 0)} / "
        f"合计 {total} tokens"
    )


async def _resolve_type_action(
    user_id: int,
    title: str | None,
    content: str,
    action: object,
    *,
    usage: dict[str, int] | None = None,
) -> dict:
    current_action = action if isinstance(action, dict) else {}
    confidence = float(current_action.get("confidence") or 0.0)
    reason = str(current_action.get("reason") or "")[:500]
    for _ in range(3):
        action_name = str(current_action.get("action") or "")
        confidence = float(current_action.get("confidence") or confidence or 0.0)
        reason = str(current_action.get("reason") or reason or "")[:500]
        if action_name == "assign":
            try:
                type_id = int(current_action.get("type_id"))
            except (TypeError, ValueError):
                return {}
            async with async_session() as db:
                kind = await get_owned_type(db, user_id, type_id)
                if not kind:
                    return {}
                return {
                    "type_id": kind.id,
                    "type_path": kind.path,
                    "suggested_path": None,
                    "confidence": confidence,
                    "reason": reason,
                }

        if action_name == "create":
            raw_path = current_action.get("path")
            if not isinstance(raw_path, list):
                return {}
            path = [
                normalize_type_name(str(segment))
                for segment in raw_path[:MAX_TYPE_DEPTH]
                if normalize_type_name(str(segment))
            ]
            if not path:
                return {}
            return {
                "type_id": None,
                "type_path": None,
                "suggested_path": path,
                "confidence": confidence,
                "reason": reason,
            }

        if action_name != "inspect":
            return {}
        try:
            type_id = int(current_action.get("type_id"))
        except (TypeError, ValueError):
            return {}
        async with async_session() as db:
            parent = await get_owned_type(db, user_id, type_id)
            if not parent:
                return {}
            children = await list_child_types(db, user_id, parent.id)
            child_options = [type_option(child) for child in children]
            parent_option = type_option(parent)

        decision = await chat_json(
            system=(
                "TYPE_CLASSIFIER_V1。你在为知识选择最具体的类型。只返回 JSON："
                '{"action":"assign|inspect|create","type_id":null或整数,'
                '"path":["一级类型","子类型"],"description":"可选说明",'
                '"confidence":0到1,"reason":"分类依据"}。'
                "已有子类型中能匹配就 assign；还需要继续查看更深层就 inspect；"
                "确实没有合适类型才 create，且最多三层。不能创建重复路径。"
            ),
            user=(
                f"当前父类型：{json.dumps(parent_option, ensure_ascii=False)}\n"
                f"子类型：{json.dumps(child_options, ensure_ascii=False)}\n"
                f"标题：{title or '无'}\n"
                f"知识内容：\n{content[:3000]}"
            ),
            usage=usage,
        )
        current_action = decision
    return {}


async def _review_chunk(
    index: int,
    total: int,
    chunk: str,
    title_hint: str,
    tags_hint: list[str],
    instruction: str,
    root_types: list[dict],
    taxonomy_snapshot: str,
    job_id: int,
    semaphore: asyncio.Semaphore,
) -> tuple[int, str, dict, float, bool, dict[str, int]]:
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
    cache_key = _review_cache_key(
        title_hint,
        tags_hint,
        instruction,
        taxonomy_snapshot,
        chunk,
    )
    usage = empty_usage()
    cached = _review_cache.get(cache_key)
    if cached is not None:
        _review_cache.move_to_end(cache_key)
        return index, chunk, cached, 0.0, True, usage

    async with semaphore:
        cached = _review_cache.get(cache_key)
        if cached is not None:
            _review_cache.move_to_end(cache_key)
            return index, chunk, cached, 0.0, True, usage

        format_failed = False
        started_at = time.perf_counter()
        try:
            result = await chat_json(
                system=(
                    "KNOWLEDGE_REVIEW_V1。你是知识审核编辑。请按输入原有结构处理，"
                    "保留关键事实、条件、步骤、问答关系、标题和列表层级；"
                    "在不改变含义的前提下，可以适当精简重复表达。"
                    "只修正明确错误、矛盾和不完整内容，不把内容改写成泛泛摘要。"
                    "只返回 JSON 对象，字段为："
                    '{"title":"可选标题","tags":["领域或检索标签"],'
                    '"content":"核心内容",'
                    '"format":"qa|note|article|dialogue|code|mixed",'
                    '"summary":"可选短摘要","issues":[{"kind":"错误/建议",'
                    '"message":"说明"}],"type_action":{"action":'
                    '"assign|inspect|create","type_id":null或整数,'
                    '"path":["一级类型","子类型"],"description":"可选说明"}}。'
                    "type_action 只能基于给定的一级类型：能直接确定就用 assign；"
                    "需要查看子类就用 inspect；确实不存在才 create。"
                    "issues 最多 5 条，每条不超过 50 字；不要编造事实。"
                ),
                user=(
                    f"用户提供的标题：{title_hint or '未提供'}\n"
                    f"用户提供的标签：{json.dumps(tags_hint, ensure_ascii=False)}\n"
                    f"用户的整理要求：{instruction}\n"
                    f"当前一级类型：{json.dumps(root_types, ensure_ascii=False)}\n"
                    f"待审核文本：\n{chunk}"
                ),
                usage=usage,
            )
        except AIJSONError as exc:
            format_failed = True
            result = {
                "title": title_hint or None,
                "tags": tags_hint,
                "content": chunk,
                "format": "mixed",
                "summary": None,
                "issues": [
                    {
                        "kind": "AI格式错误",
                        "message": str(exc),
                    },
                    {
                        "kind": "人工审核",
                        "message": "已保留原文本，请人工检查标题、内容和类型。",
                    },
                ],
                "type_action": {},
            }
        elapsed = time.perf_counter() - started_at
        await publish(
            job_id,
            "ai_call",
            {
                "index": index + 1,
                "total": total,
                "stage": "review",
                "usage": usage,
                "elapsed_seconds": round(elapsed, 2),
                "message": (
                    f"第 {index + 1}/{total} 段审核调用"
                    f"{'失败' if format_failed else '完成'}："
                    f"{_usage_text(usage)}，耗时 {elapsed:.1f} 秒"
                ),
            },
        )
        if not format_failed:
            _review_cache[cache_key] = result
            _review_cache.move_to_end(cache_key)
            while len(_review_cache) > _review_cache_limit:
                _review_cache.popitem(last=False)
    return index, chunk, result, elapsed, False, usage


async def review_node(state: IngestState) -> IngestState:
    count = 0
    async with async_session() as db:
        job = await db.get(IngestJob, state["job_id"])
        if not job:
            raise RuntimeError("入库任务不存在")
        title_hint = job.title_hint or ""
        tags_hint = job.input_tags or []
        instruction = job.instruction or "按通俗、准确、结构清晰的方式整理"
        roots = await list_root_types(db, state["user_id"])
        root_types = [type_option(kind) for kind in roots]
        all_types = list(
            (
                await db.scalars(
                    select(KnowledgeType)
                    .where(KnowledgeType.user_id == state["user_id"])
                    .order_by(KnowledgeType.path)
                )
            ).all()
        )
        taxonomy_snapshot = hashlib.sha256(
            "\n".join(f"{kind.id}:{kind.path}" for kind in all_types).encode("utf-8")
        ).hexdigest()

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
                tags_hint,
                instruction,
                root_types,
                taxonomy_snapshot,
                state["job_id"],
                semaphore,
            )
        )
        for index, chunk in enumerate(state["chunks"])
    ]

    completed = 0
    try:
        for future in asyncio.as_completed(tasks):
            index, chunk, result, elapsed, cached, usage = await future
            completed += 1
            content = str(result.get("content") or chunk).strip()
            title = str(result.get("title") or title_hint or "").strip() or None
            tags = _unique_strings(result.get("tags"))
            tags = _unique_strings([*tags, *tags_hint])
            issues = (
                result.get("issues")
                if isinstance(result.get("issues"), list)
                else []
            )
            type_started_at = time.perf_counter()
            type_usage = empty_usage()
            type_resolution = await _resolve_type_action(
                state["user_id"],
                title,
                content,
                result.get("type_action"),
                usage=type_usage,
            )
            type_elapsed = time.perf_counter() - type_started_at
            if type_usage.get("calls"):
                await publish(
                    state["job_id"],
                    "ai_call",
                    {
                        "index": index + 1,
                        "total": total,
                        "stage": "type_classification",
                        "usage": type_usage,
                        "elapsed_seconds": round(type_elapsed, 2),
                        "message": (
                            f"第 {index + 1}/{total} 段类型判断完成："
                            f"{_usage_text(type_usage)}，耗时 {type_elapsed:.1f} 秒"
                        ),
                    },
                )
            type_id = type_resolution.get("type_id")
            type_path = type_resolution.get("type_path")
            suggested_path = type_resolution.get("suggested_path")
            content_format = str(result.get("format") or "mixed")[:20]
            summary = str(result.get("summary") or "").strip() or None

            async with async_session() as db:
                item = KnowledgeItem(
                    user_id=state["user_id"],
                    source_job_id=state["job_id"],
                    type_id=type_id,
                    title=title,
                    content=content,
                    content_format=content_format,
                    summary=summary,
                    suggested_type_path=suggested_path,
                    type_confidence=type_resolution.get("confidence"),
                    type_reason=type_resolution.get("reason"),
                    status="pending_review",
                    ai_notes=issues,
                )
                db.add(item)
                await db.flush()
                for tag_name in tags:
                    tag = await db.scalar(
                        select(KnowledgeTag).where(
                            KnowledgeTag.user_id == state["user_id"],
                            KnowledgeTag.name == tag_name[:50],
                        )
                    )
                    if not tag:
                        tag = KnowledgeTag(
                            user_id=state["user_id"],
                            name=tag_name[:50],
                        )
                        db.add(tag)
                        await db.flush()
                    db.add(KnowledgeEntryTag(entry_id=item.id, tag_id=tag.id))
                await db.commit()

            count += 1
            progress = 20 + int((completed / total) * 70)
            timing = (
                "主审核缓存命中"
                if cached
                else (
                    f"主审核 {_usage_text(usage)}，"
                    f"耗时 {elapsed:.1f} 秒"
                )
            )
            type_timing = (
                f"类型判断 {_usage_text(type_usage)}，"
                f"耗时 {type_elapsed:.1f} 秒"
                if type_usage.get("calls")
                else "类型判断未调用模型"
            )
            result_message = (
                f"第 {index + 1}/{total} 段整理完成："
                f"{title or f'片段 {index + 1}'}"
                f"（{type_path or ('/'.join(suggested_path) if suggested_path else '类型待确认')}，"
                f"{timing}；{type_timing}；{len(issues)} 条审核提示）"
            )
            await _update_job(
                state["job_id"],
                stage="reviewing",
                progress=progress,
                message=result_message,
            )
            await publish(
                state["job_id"],
                "draft",
                {
                    "index": count,
                    "total": total,
                    "title": title,
                    "tags": tags,
                    "type_path": type_path,
                    "suggested_type_path": suggested_path,
                    "issues": len(issues),
                    "cached": cached,
                    "elapsed_seconds": round(elapsed, 2),
                    "usage": usage,
                    "type_usage": type_usage,
                    "type_elapsed_seconds": round(type_elapsed, 2),
                    "message": result_message,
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
            roots = await list_root_types(db, user_id)
            root_types = [type_option(kind) for kind in roots]

        for index, item in enumerate(items):
            async with async_session() as db:
                tag_ids = list(
                    (
                        await db.scalars(
                            select(KnowledgeEntryTag.tag_id).where(
                                KnowledgeEntryTag.entry_id == item.id
                            )
                        )
                    ).all()
                )
                tags = list(
                    (
                        await db.scalars(
                            select(KnowledgeTag.name).where(
                                KnowledgeTag.id.in_(tag_ids)
                            )
                        )
                    ).all()
                )
            result = await chat_json(
                system=(
                    "你是知识编辑。按用户要求修改一条知识，只返回 JSON："
                    '{"title":"可选标题","tags":["标签"],'
                    '"content":"内容","format":"qa|note|article|dialogue|code|mixed",'
                    '"summary":"可选摘要","issues":[{"kind":"建议","message":"说明"}],'
                    '"type_action":{"action":"assign|inspect|create","type_id":null或整数,'
                    '"path":["一级类型","子类型"],"description":"可选说明",'
                    '"confidence":0到1,"reason":"分类依据"}}'
                ),
                user=(
                    f"修改要求：{instruction}\n"
                    f"原标题：{item.title or '无'}\n"
                    f"原标签：{json.dumps(tags, ensure_ascii=False)}\n"
                    f"当前一级类型：{json.dumps(root_types, ensure_ascii=False)}\n"
                    f"原内容：{item.content}"
                ),
            )
            new_title = str(result.get("title") or item.title or "").strip() or None
            new_tags = _unique_strings([*_unique_strings(result.get("tags")), *tags])
            type_resolution = await _resolve_type_action(
                user_id,
                new_title,
                str(result.get("content") or item.content),
                result.get("type_action"),
            )
            async with async_session() as db:
                current = await db.get(KnowledgeItem, item.id)
                if not current:
                    continue
                current.title = new_title
                current.content = str(result.get("content") or current.content)
                current.content_format = str(
                    result.get("format") or current.content_format
                )[:20]
                current.summary = str(result.get("summary") or "").strip() or None
                issues = result.get("issues")
                current.ai_notes = issues if isinstance(issues, list) else current.ai_notes
                current.type_id = type_resolution.get("type_id")
                current.suggested_type_path = type_resolution.get("suggested_path")
                current.type_confidence = type_resolution.get("confidence")
                current.type_reason = type_resolution.get("reason")
                await db.execute(
                    delete(KnowledgeEntryTag).where(
                        KnowledgeEntryTag.entry_id == current.id
                    )
                )
                for tag_name in new_tags:
                    tag = await db.scalar(
                        select(KnowledgeTag).where(
                            KnowledgeTag.user_id == user_id,
                            KnowledgeTag.name == tag_name[:50],
                        )
                    )
                    if not tag:
                        tag = KnowledgeTag(user_id=user_id, name=tag_name[:50])
                        db.add(tag)
                        await db.flush()
                    db.add(KnowledgeEntryTag(entry_id=current.id, tag_id=tag.id))
                await db.commit()
            await _update_job(
                job_id,
                status="revising",
                stage=f"revising {index + 1}/{len(items)}",
                progress=5 + int(((index + 1) / max(1, len(items))) * 90),
                message=(
                    f"AI 正在修改第 {index + 1}/{len(items)} 条："
                    f"{new_title or current.id}"
                ),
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
        entry_tags = list(
            (
                await db.execute(
                    select(KnowledgeEntryTag.entry_id, KnowledgeTag.name)
                    .join(KnowledgeTag, KnowledgeTag.id == KnowledgeEntryTag.tag_id)
                    .where(KnowledgeEntryTag.entry_id.in_(item_ids))
                )
            ).all()
        )
    tags_by_entry: dict[int, list[str]] = {}
    for entry_id, tag_name in entry_tags:
        tags_by_entry.setdefault(entry_id, []).append(tag_name)
    try:
        vectors = await embed_texts(
            [
                "\n".join(
                    [
                        item.title or "",
                        *tags_by_entry.get(item.id, []),
                        item.content,
                    ]
                )
                for item in items
            ]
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
