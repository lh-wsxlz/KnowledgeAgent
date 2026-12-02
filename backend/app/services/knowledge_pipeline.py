import asyncio
import hashlib
import json
import logging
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
from app.services.chunking import build_chunk_sample, split_text
from app.services.events import publish
from app.services.files import extract_text
from app.services.job_state import KnowledgeJobState
from app.services.taxonomy import (
    ensure_type,
    get_owned_type,
    list_types,
    normalize_text,
    normalize_type_name,
    type_option,
)


_background_tasks: set[asyncio.Task] = set()
_review_cache: OrderedDict[str, dict] = OrderedDict()
_review_cache_limit = 100
logger = logging.getLogger(__name__)


class IngestState(TypedDict, total=False):
    job_id: int
    user_id: int
    text: str
    chunk_strategy: str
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


async def plan_chunks_node(state: IngestState) -> IngestState:
    if len(state["text"]) <= settings.CHUNK_SIZE:
        return {"chunk_strategy": "plain"}

    await _update_job(
        state["job_id"],
        stage="planning_chunks",
        progress=12,
        message="AI 正在查看文档结构，选择能够保留标题和问答关系的切块方式",
    )
    usage = empty_usage()
    started_at = time.perf_counter()
    try:
        result = await chat_json(
            system=(
                "CHUNK_PLAN_V1。你是文档切块策略分类器。"
                "只根据给出的结构样本选择一种策略，只返回 JSON："
                '{"strategy":"qa|heading_article|plain|mixed","reason":"简短理由"}。'
                "qa：问答对是主要结构，问题和答案必须留在一起；"
                "heading_article：标题下有多段正文；"
                "plain：普通连续笔记；mixed：多种结构并存。"
            ),
            user=build_chunk_sample(
                state["text"],
                settings.AI_CHUNK_PLAN_SAMPLE_CHARS,
            ),
            usage=usage,
            max_tokens=settings.AI_CHUNK_PLAN_MAX_TOKENS,
        )
        strategy = str(result.get("strategy") or "").strip()
        if strategy not in {"qa", "heading_article", "plain", "mixed"}:
            strategy = "plain"
    except Exception as exc:
        strategy = "plain"
        result = {"reason": f"策略判断失败，使用普通分段：{str(exc)[:160]}"}

    elapsed = time.perf_counter() - started_at
    await publish(
        state["job_id"],
        "ai_call",
        {
            "stage": "chunk_plan",
            "usage": usage,
            "elapsed_seconds": round(elapsed, 2),
            "strategy": strategy,
            "message": (
                f"切块策略：{strategy}；{_usage_text(usage)}，"
                f"耗时 {elapsed:.1f} 秒"
            ),
        },
    )
    return {"chunk_strategy": strategy}


async def chunk_node(state: IngestState) -> IngestState:
    strategy = state.get("chunk_strategy", "plain")
    chunks = split_text(state["text"], strategy)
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
            "strategy": strategy,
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
    previous_context: str,
    chunk: str,
) -> str:
    value = (
        f"{settings.OPENAI_MODEL}\n{title_hint}\n"
        f"{json.dumps(tags_hint, ensure_ascii=False)}\n"
        f"{instruction}\n{taxonomy_snapshot}\n{previous_context}\n{chunk}"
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


def _fallback_point_title(content: str) -> str:
    first_line = next(
        (line.strip() for line in content.splitlines() if line.strip()),
        content.strip(),
    )
    return first_line[:80] or "未命名知识点"


def _review_points(
    result: dict,
    chunk: str,
    title_hint: str,
) -> list[dict]:
    points = result.get("points")
    if not isinstance(points, list) or not points:
        points = [result]

    normalized: list[dict] = []
    for point in points[:8]:
        if not isinstance(point, dict):
            continue
        content = str(point.get("content") or chunk).strip()
        if not content:
            continue
        title = str(point.get("title") or "").strip()
        body = "\n".join(
            line
            for line in content.splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ).strip()
        placeholder = any(
            phrase in body
            for phrase in ("正文为空", "没有正文", "暂无具体内容", "无法整理")
        )
        if not body or placeholder or normalize_text(body) == normalize_text(title):
            continue
        normalized.append(
            {
                **point,
                "content": content,
                "title": title
                or (
                    title_hint
                    if len(points) == 1 and title_hint
                    else _fallback_point_title(content)
                ),
            }
        )
    return normalized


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


def _normalize_confidence(value: object) -> float | None:
    if value is None or value == "":
        return None
    try:
        confidence = float(value)
    except (TypeError, ValueError):
        return None
    return confidence if 0 < confidence <= 1 else None


async def _resolve_type_action(
    user_id: int,
    action: object,
) -> dict:
    decision = action if isinstance(action, dict) else {}
    action_name = str(decision.get("action") or "")
    confidence = _normalize_confidence(decision.get("confidence"))
    reason = str(decision.get("reason") or "")[:500]
    if action_name == "assign":
        try:
            type_id = int(decision.get("type_id"))
        except (TypeError, ValueError):
            return {}
        async with async_session() as db:
            kind = await get_owned_type(db, user_id, type_id)
        if not kind:
            return {}
        return {
            "type_id": kind.id,
            "type_name": kind.name,
            "suggested_name": None,
            "confidence": confidence,
            "reason": reason,
        }
    if action_name == "create":
        name = normalize_type_name(str(decision.get("name") or ""))
        if not name:
            return {}
        return {
            "type_id": None,
            "type_name": None,
            "suggested_name": name,
            "confidence": confidence,
            "reason": reason,
        }
    return {}


async def _review_chunk(
    index: int,
    total: int,
    chunk: str,
    previous_context: str,
    title_hint: str,
    tags_hint: list[str],
    instruction: str,
    all_types: list[dict],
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
        previous_context,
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
                    "KNOWLEDGE_REVIEW_V2。你是知识审核编辑。"
                    "把待审核文本拆成一个或多个独立知识点，每个标题只对应一个内容。"
                    "保留关键事实、条件、步骤、问答关系、标题和列表层级；"
                    "在不改变含义的前提下，可以适当精简重复表达。"
                    "只修正明确错误、矛盾和不完整内容，不把内容改写成泛泛摘要。"
                    "一问一答应形成一个知识点，问题作为标题，答案作为内容；"
                    "多个并列问答必须拆成多个知识点，不能合并到一个标题下。"
                    "没有明确标题的知识点自行生成具体、可检索的短标题。"
                    "相邻短句通常属于同一知识点，只有主题明显不同才拆开。"
                    "只有标题、正文缺失的片段不要生成知识点；"
                    "不要输出“正文为空”“暂无可整理内容”等占位说明。"
                    "只返回 JSON 对象，字段为："
                    '{"points":[{"title":"具体标题","tags":["检索标签"],'
                    '"content":"只属于该标题的内容",'
                    '"format":"qa|note|article|dialogue|code|mixed",'
                    '"summary":"可选短摘要","issues":[{"kind":"错误/建议",'
                    '"message":"说明"}],"type_action":{"action":'
                    '"assign|create","type_id":null或整数,"name":"新类型名",'
                    '"description":"可选说明","confidence":0到1,'
                    '"reason":"简短分类依据"}}]}。'
                    "points 最多 8 条，通常优先 1-4 条；"
                    "不要为了增加条目而把一句话单独成点，也不要重复内容。"
                    "type_action 基于给定的扁平类型：能匹配就 assign；"
                    "确实不存在才 create 一个简短的新类型名。"
                    "issues 最多 5 条，每条不超过 50 字；不要编造事实。"
                ),
                user=(
                    f"用户提供的标题：{title_hint or '未提供'}\n"
                    f"用户提供的标签：{json.dumps(tags_hint, ensure_ascii=False)}\n"
                    f"用户的整理要求：{instruction}\n"
                    f"当前类型：{json.dumps(all_types, ensure_ascii=False)}\n"
                    f"上一段末尾（仅用于判断内容是否连续，不要写入结果）：\n"
                    f"{previous_context or '无'}\n"
                    f"待审核文本：\n{chunk}"
                ),
                usage=usage,
            )
        except AIJSONError as exc:
            format_failed = True
            result = {
                "points": [
                    {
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
                ],
            }
        elapsed = time.perf_counter() - started_at
        await publish(
            job_id,
            "ai_call",
            {
                "index": index + 1,
                "total": total,
                "stage": "review",
                "points": (
                    len(result.get("points", []))
                    if isinstance(result.get("points"), list)
                    else 0
                ),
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
        all_types = list(
            (
                await db.scalars(
                    select(KnowledgeType)
                    .where(KnowledgeType.user_id == state["user_id"])
                    .order_by(KnowledgeType.name)
                )
            ).all()
        )
        type_options = [type_option(kind) for kind in all_types]
        taxonomy_snapshot = hashlib.sha256(
            "\n".join(f"{kind.id}:{kind.name}" for kind in all_types).encode("utf-8")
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
                state["chunks"][index - 1][-settings.CHUNK_CONTEXT_CHARS :]
                if index > 0
                else "",
                title_hint,
                tags_hint,
                instruction,
                type_options,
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
            points = _review_points(result, chunk, title_hint)

            created_titles: list[str] = []
            first_type_name = None
            first_suggested_name = None
            for point in points:
                content = point["content"]
                title = point["title"]
                tags = _unique_strings(point.get("tags"))
                tags = _unique_strings([*tags, *tags_hint])
                issues = (
                    point.get("issues")
                    if isinstance(point.get("issues"), list)
                    else []
                )
                type_resolution = await _resolve_type_action(
                    state["user_id"],
                    point.get("type_action"),
                )
                type_name = type_resolution.get("type_name")
                suggested_name = type_resolution.get("suggested_name")
                first_type_name = first_type_name or type_name
                first_suggested_name = first_suggested_name or suggested_name

                async with async_session() as db:
                    item = KnowledgeItem(
                        user_id=state["user_id"],
                        source_job_id=state["job_id"],
                        type_id=type_resolution.get("type_id"),
                        title=title,
                        content=content,
                        content_format=str(point.get("format") or "mixed")[:20],
                        summary=(
                            str(point.get("summary") or "").strip() or None
                        ),
                        suggested_type_name=suggested_name,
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
                        db.add(
                            KnowledgeEntryTag(entry_id=item.id, tag_id=tag.id)
                        )
                    await db.commit()

                count += 1
                created_titles.append(title or f"知识 {item.id}")

            progress = 20 + int((completed / total) * 70)
            timing = (
                "主审核缓存命中"
                if cached
                else (
                    f"主审核 {_usage_text(usage)}，"
                    f"耗时 {elapsed:.1f} 秒"
                )
            )
            result_message = (
                f"第 {index + 1}/{total} 段整理完成，"
                f"生成 {len(created_titles)} 个知识点："
                f"{' / '.join(created_titles[:3]) or '无有效知识点'}"
                f"（{first_type_name or first_suggested_name or '类型待确认'}，"
                f"{timing}）"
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
                    "titles": created_titles,
                    "point_count": len(created_titles),
                    "type_name": first_type_name,
                    "suggested_type_name": first_suggested_name,
                    "cached": cached,
                    "elapsed_seconds": round(elapsed, 2),
                    "usage": usage,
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
                message=f"生成了 {job.draft_count} 个知识点，请审核后入库。",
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
            "message": (
                f"已生成 {state.get('draft_count', 0)} 个知识点草稿，"
                "等待你整批审核"
            ),
        },
    )
    return state


builder = StateGraph(IngestState)
builder.add_node("extract", extract_node)
builder.add_node("plan_chunks", plan_chunks_node)
builder.add_node("chunk", chunk_node)
builder.add_node("review", review_node)
builder.add_node("finish", finish_node)
builder.add_edge(START, "extract")
builder.add_edge("extract", "plan_chunks")
builder.add_edge("plan_chunks", "chunk")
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
                KnowledgeItem.deleted_at.is_(None),
            )
            if knowledge_ids:
                statement = statement.where(KnowledgeItem.id.in_(knowledge_ids))
            items = list((await db.scalars(statement)).all())
            all_types = await list_types(db, user_id)
            type_options = [type_option(kind) for kind in all_types]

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
                    '"type_action":{"action":"assign|create","type_id":null或整数,'
                    '"name":"新类型名","description":"可选说明",'
                    '"confidence":0到1,"reason":"分类依据"}}'
                ),
                user=(
                    f"修改要求：{instruction}\n"
                    f"原标题：{item.title or '无'}\n"
                    f"原标签：{json.dumps(tags, ensure_ascii=False)}\n"
                    f"当前类型：{json.dumps(type_options, ensure_ascii=False)}\n"
                    f"原内容：{item.content}"
                ),
            )
            new_title = str(result.get("title") or item.title or "").strip() or None
            new_tags = _unique_strings([*_unique_strings(result.get("tags")), *tags])
            type_resolution = await _resolve_type_action(
                user_id,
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
                current.suggested_type_name = type_resolution.get("suggested_name")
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
    except Exception as exc:
        logger.warning(
            "Embedding generation failed for %s knowledge items: %s",
            len(items),
            exc,
        )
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
