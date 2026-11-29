import json
import math
import uuid
from datetime import date, datetime, time, timedelta
from pathlib import Path

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.api.deps import get_current_user
from app.config import settings
from app.database import get_db
from app.models.knowledge import (
    IngestJob,
    IngestJobEvent,
    KnowledgeEntryTag,
    KnowledgeItem,
    KnowledgeQueryLink,
    KnowledgeTag,
    KnowledgeType,
    Notification,
)
from app.models.assistant import AgentAction
from app.models.users import User, utc_now
from app.schemas.knowledge import (
    DashboardOut,
    BatchResultOut,
    IngestJobOut,
    IngestJobEventOut,
    JobDetailOut,
    KnowledgeListOut,
    KnowledgeBatchInput,
    KnowledgeOut,
    KnowledgeQueryLinkOut,
    KnowledgeTypeCreate,
    KnowledgeTypeOut,
    KnowledgeTypeUpdate,
    KnowledgeUpdate,
    RevisionRequest,
    ReviewDraftIdsInput,
    ReviewDraftTypeInput,
    TextIngestInput,
    TypeMergeInput,
    TypeDeleteImpactOut,
    TypeDeleteInput,
    TypeSuggestionOut,
    TypeSuggestionResponse,
)
from app.services.ai_client import chat_json
from app.services.events import stream_job_events
from app.services.files import SUPPORTED_SUFFIXES
from app.services.knowledge_pipeline import (
    embed_knowledge_items,
    run_ingest_job,
    run_revision_job,
    start_background,
)
from app.services.taxonomy import (
    ensure_type,
    get_owned_type,
    normalize_text,
    normalize_type_name,
)


router = APIRouter(prefix="/knowledge", tags=["knowledge"])


async def _type_for_user(
    db: AsyncSession,
    type_id: int | None,
    user_id: int,
) -> KnowledgeType | None:
    if type_id is None:
        return None
    kind = await db.get(KnowledgeType, type_id)
    if not kind or kind.user_id != user_id:
        raise HTTPException(status_code=404, detail="知识类型不存在")
    return kind


async def _owned_job(db: AsyncSession, job_id: int, user_id: int) -> IngestJob:
    job = await db.get(IngestJob, job_id)
    if not job or job.user_id != user_id:
        raise HTTPException(status_code=404, detail="入库任务不存在")
    return job


def _pending_drafts_exist():
    return exists(
        select(KnowledgeItem.id).where(
            KnowledgeItem.source_job_id == IngestJob.id,
            KnowledgeItem.user_id == IngestJob.user_id,
            KnowledgeItem.status == "pending_review",
            KnowledgeItem.deleted_at.is_(None),
        )
    )


async def _review_draft_count(
    db: AsyncSession,
    user_id: int,
    job_id: int,
) -> int:
    return int(
        await db.scalar(
            select(func.count())
            .select_from(KnowledgeItem)
            .where(
                KnowledgeItem.user_id == user_id,
                KnowledgeItem.source_job_id == job_id,
                KnowledgeItem.status == "pending_review",
                KnowledgeItem.deleted_at.is_(None),
            )
        )
        or 0
    )


async def _settle_review_job(
    db: AsyncSession,
    job: IngestJob,
    user_id: int,
) -> int:
    await db.flush()
    remaining = await _review_draft_count(db, user_id, job.id)
    job.draft_count = remaining
    if remaining:
        job.status = "pending_review"
        job.stage = "pending_review"
        job.progress = 100
        return remaining

    job.status = "completed"
    job.stage = "completed"
    job.progress = 100
    job.completed_at = utc_now()
    notifications = list(
        (
            await db.scalars(
                select(Notification).where(
                    Notification.user_id == user_id,
                    Notification.related_id == job.id,
                    Notification.kind == "knowledge_review",
                    Notification.is_read.is_(False),
                )
            )
        ).all()
    )
    for notification in notifications:
        notification.is_read = True
    return 0


def _clean_strings(values: list[str], limit: int) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = value.strip()[:limit]
        normalized = normalize_text(text)
        if normalized and normalized not in seen:
            seen.add(normalized)
            cleaned.append(text)
    return cleaned


async def _replace_tags(
    db: AsyncSession,
    entry_id: int,
    user_id: int,
    tags: list[str] | None,
) -> None:
    from sqlalchemy import delete

    if tags is not None:
        await db.execute(
            delete(KnowledgeEntryTag).where(KnowledgeEntryTag.entry_id == entry_id)
        )
        for name in _clean_strings(tags, 50):
            tag = await db.scalar(
                select(KnowledgeTag).where(
                    KnowledgeTag.user_id == user_id,
                    KnowledgeTag.name == name,
                )
            )
            if not tag:
                tag = KnowledgeTag(user_id=user_id, name=name)
                db.add(tag)
                await db.flush()
            db.add(KnowledgeEntryTag(entry_id=entry_id, tag_id=tag.id))


async def _knowledge_outputs(
    db: AsyncSession,
    items: list[KnowledgeItem],
) -> list[KnowledgeOut]:
    if not items:
        return []
    item_ids = [item.id for item in items]
    query_link_rows = list(
        (
            await db.scalars(
                select(KnowledgeQueryLink)
                .where(KnowledgeQueryLink.entry_id.in_(item_ids))
                .order_by(KnowledgeQueryLink.last_seen_at.desc())
            )
        ).all()
    )
    links_by_entry: dict[int, list[KnowledgeQueryLink]] = {}
    for link in query_link_rows:
        links_by_entry.setdefault(link.entry_id, []).append(link)
    tag_rows = list(
        (
            await db.execute(
                select(KnowledgeEntryTag.entry_id, KnowledgeTag.name)
                .join(KnowledgeTag, KnowledgeTag.id == KnowledgeEntryTag.tag_id)
                .where(KnowledgeEntryTag.entry_id.in_(item_ids))
            )
        ).all()
    )
    tags_by_entry: dict[int, list[str]] = {}
    for entry_id, tag_name in tag_rows:
        tags_by_entry.setdefault(entry_id, []).append(tag_name)
    type_ids = {item.type_id for item in items if item.type_id is not None}
    type_names: dict[int, str] = {}
    if type_ids:
        type_names = {
            kind.id: kind.name
            for kind in (
                await db.scalars(
                    select(KnowledgeType).where(KnowledgeType.id.in_(type_ids))
                )
            ).all()
        }
    return [
        KnowledgeOut(
            id=item.id,
            source_job_id=item.source_job_id,
            type_id=item.type_id,
            type_name=type_names.get(item.type_id) if item.type_id else None,
            suggested_type_name=item.suggested_type_name,
            type_confidence=item.type_confidence,
            type_reason=item.type_reason,
            title=item.title,
            query_links=[
                KnowledgeQueryLinkOut.model_validate(link)
                for link in links_by_entry.get(item.id, [])
            ],
            tags=tags_by_entry.get(item.id, []),
            content=item.content,
            content_format=item.content_format,
            summary=item.summary,
            status=item.status,
            ai_notes=item.ai_notes,
            created_at=item.created_at,
            updated_at=item.updated_at,
        )
        for item in items
    ]


async def _entry_search_text_map(
    db: AsyncSession,
    items: list[KnowledgeItem],
) -> dict[int, str]:
    if not items:
        return {}
    item_ids = [item.id for item in items]
    query_links = list(
        (
            await db.scalars(
                select(KnowledgeQueryLink).where(
                    KnowledgeQueryLink.entry_id.in_(item_ids)
                )
            )
        ).all()
    )
    tags = list(
        (
            await db.execute(
                select(KnowledgeEntryTag.entry_id, KnowledgeTag.name)
                .join(KnowledgeTag, KnowledgeTag.id == KnowledgeEntryTag.tag_id)
                .where(KnowledgeEntryTag.entry_id.in_(item_ids))
            )
        ).all()
    )
    result = {
        item.id: "\n".join([item.title or "", item.content])
        for item in items
    }
    for link in query_links:
        result[link.entry_id] += f"\n{link.question_text}"
    for entry_id, tag_name in tags:
        result[entry_id] += f"\n{tag_name}"
    return result


@router.get("/types", response_model=list[KnowledgeTypeOut])
async def list_types(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[KnowledgeType]:
    return list(
        (
            await db.scalars(
                select(KnowledgeType)
                .where(KnowledgeType.user_id == user.id)
                .order_by(KnowledgeType.name)
            )
        ).all()
    )


@router.post(
    "/types",
    response_model=KnowledgeTypeOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_type(
    payload: KnowledgeTypeCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> KnowledgeType:
    name = normalize_type_name(payload.name)
    if not name:
        raise HTTPException(status_code=422, detail="类型名称不能为空")
    existing = await db.scalar(
        select(KnowledgeType).where(
            KnowledgeType.user_id == user.id,
            KnowledgeType.normalized_name == normalize_text(name),
        )
    )
    if existing:
        raise HTTPException(status_code=409, detail="知识类型已存在")
    kind = await ensure_type(db, user.id, name, description=payload.description)
    if not kind:
        raise HTTPException(status_code=422, detail="类型名称无效")
    await db.commit()
    await db.refresh(kind)
    return kind


@router.patch("/types/{type_id}", response_model=KnowledgeTypeOut)
async def update_type(
    type_id: int,
    payload: KnowledgeTypeUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> KnowledgeType:
    kind = await _type_for_user(db, type_id, user.id)
    if not kind:
        raise HTTPException(status_code=404, detail="类型不存在")
    if payload.name:
        name = normalize_type_name(payload.name)
        if not name:
            raise HTTPException(status_code=422, detail="类型名称不能为空")
        normalized_name = normalize_text(name)
        conflict = await db.scalar(
            select(KnowledgeType.id).where(
                KnowledgeType.user_id == user.id,
                KnowledgeType.normalized_name == normalized_name,
                KnowledgeType.id != kind.id,
            )
        )
        if conflict:
            raise HTTPException(status_code=409, detail="知识类型已存在")
        kind.name = name
        kind.normalized_name = normalized_name
    if payload.description is not None:
        kind.description = payload.description
    await db.commit()
    await db.refresh(kind)
    return kind


@router.delete("/types/{type_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_type(
    type_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    kind = await _type_for_user(db, type_id, user.id)
    if not kind:
        raise HTTPException(status_code=404, detail="类型不存在")
    if await db.scalar(
        select(KnowledgeItem.id).where(KnowledgeItem.type_id == kind.id).limit(1)
    ):
        raise HTTPException(status_code=409, detail="该类型仍有关联知识")
    await db.delete(kind)
    await db.commit()


@router.get("/types/{type_id}/delete-impact", response_model=TypeDeleteImpactOut)
async def type_delete_impact(
    type_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TypeDeleteImpactOut:
    kind = await _type_for_user(db, type_id, user.id)
    if not kind:
        raise HTTPException(status_code=404, detail="类型不存在")
    knowledge_count = int(
        await db.scalar(
            select(func.count())
            .select_from(KnowledgeItem)
            .where(
                KnowledgeItem.type_id == kind.id,
                KnowledgeItem.deleted_at.is_(None),
            )
        )
        or 0
    )
    samples = list(
        (
            await db.scalars(
                select(KnowledgeItem)
                .where(
                    KnowledgeItem.type_id == kind.id,
                    KnowledgeItem.deleted_at.is_(None),
                )
                .limit(5)
            )
        ).all()
    )
    sample_titles: list[str] = []
    for item in samples:
        if item.title:
            sample_titles.append(item.title)
            continue
        question = await db.scalar(
            select(KnowledgeQueryLink.question_text)
            .where(KnowledgeQueryLink.entry_id == item.id)
            .limit(1)
        )
        sample_titles.append(question or f"知识 {item.id}")
    return TypeDeleteImpactOut(
        type_id=kind.id,
        name=kind.name,
        knowledge_count=knowledge_count,
        sample_titles=sample_titles,
    )


@router.post("/types/{type_id}/delete", status_code=status.HTTP_204_NO_CONTENT)
async def delete_type_with_strategy(
    type_id: int,
    payload: TypeDeleteInput,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    kind = await _type_for_user(db, type_id, user.id)
    if not kind:
        raise HTTPException(status_code=404, detail="类型不存在")
    target_type_id = None
    if payload.knowledge_action == "move":
        target = await _type_for_user(db, payload.target_type_id, user.id)
        if not target or target.id == kind.id:
            raise HTTPException(status_code=422, detail="请选择有效的目标类型")
        target_type_id = target.id
    await db.execute(
        KnowledgeItem.__table__.update()
        .where(KnowledgeItem.type_id == kind.id)
        .values(type_id=target_type_id)
    )
    await db.delete(kind)
    await db.commit()


@router.post("/types/merge", response_model=KnowledgeTypeOut)
async def merge_types(
    payload: TypeMergeInput,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> KnowledgeType:
    source = await _type_for_user(db, payload.source_id, user.id)
    target = await _type_for_user(db, payload.target_id, user.id)
    if not source or not target:
        raise HTTPException(status_code=404, detail="类型不存在")
    if source.id == target.id:
        raise HTTPException(status_code=400, detail="不能合并到自身")
    await db.execute(
        KnowledgeItem.__table__.update()
        .where(KnowledgeItem.type_id == source.id)
        .values(type_id=target.id)
    )
    await db.delete(source)
    await db.commit()
    await db.refresh(target)
    return target


@router.post("/types/suggestions", response_model=TypeSuggestionResponse)
async def suggest_type_changes(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TypeSuggestionResponse:
    kinds = list(
        (
            await db.scalars(
                select(KnowledgeType)
                .where(KnowledgeType.user_id == user.id)
                .order_by(KnowledgeType.name)
            )
        ).all()
    )
    if len(kinds) < 2:
        return TypeSuggestionResponse()
    catalog = [
        {
            "id": kind.id,
            "name": kind.name,
            "description": kind.description,
        }
        for kind in kinds
    ]
    result = await chat_json(
        system=(
            "TYPE_MAINTENANCE_V1。检查重复或命名不清晰的类型。"
            "只返回 JSON："
            '{"suggestions":[{"action":"merge|rename","source_id":整数,'
            '"target_id":整数或null,"new_name":"仅rename需要","reason":"原因"}]}。'
            "只提出建议，不执行。没有可靠建议时返回空数组。"
        ),
        user=json.dumps(catalog, ensure_ascii=False),
    )
    valid_ids = {kind.id for kind in kinds}
    suggestions: list[TypeSuggestionOut] = []
    raw = result.get("suggestions")
    if isinstance(raw, list):
        for item in raw[:20]:
            if not isinstance(item, dict):
                continue
            action = str(item.get("action") or "")
            try:
                source_id = int(item.get("source_id"))
                target_id = (
                    int(item["target_id"])
                    if item.get("target_id") is not None
                    else None
                )
            except (TypeError, ValueError, KeyError):
                continue
            if action not in {"merge", "rename"} or source_id not in valid_ids:
                continue
            if target_id is not None and target_id not in valid_ids:
                continue
            new_name = str(item.get("new_name") or "").strip() or None
            if action == "merge" and target_id is None:
                continue
            if action == "rename" and not new_name:
                continue
            suggestions.append(
                TypeSuggestionOut(
                    action=action,
                    source_id=source_id,
                    target_id=target_id,
                    new_name=new_name,
                    reason=str(item.get("reason") or "AI 建议")[:500],
                )
            )
    return TypeSuggestionResponse(suggestions=suggestions)


@router.post(
    "/ingest/text",
    response_model=IngestJobOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def ingest_text(
    payload: TextIngestInput,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> IngestJob:
    job = IngestJob(
        user_id=user.id,
        kind="text",
        input_text=payload.content,
        title_hint=payload.title,
        input_tags=_clean_strings(payload.tags, 50),
        instruction=payload.instruction,
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)
    start_background(run_ingest_job(job.id, user.id))
    return job


@router.post(
    "/ingest/file",
    response_model=IngestJobOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def ingest_file(
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    tags: str | None = Form(default=None),
    instruction: str | None = Form(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> IngestJob:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise HTTPException(status_code=400, detail="仅支持 PDF、DOCX 和 TXT 文件")

    data = await file.read(settings.MAX_UPLOAD_BYTES + 1)
    if not data:
        raise HTTPException(status_code=400, detail="上传文件为空")
    if len(data) > settings.MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="文件超过 20 MB")

    settings.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    stored_path = settings.UPLOAD_DIR / f"{uuid.uuid4().hex}{suffix}"
    stored_path.write_bytes(data)

    job = IngestJob(
        user_id=user.id,
        kind="file",
        original_name=file.filename,
        mime_type=file.content_type,
        stored_path=str(stored_path),
        title_hint=title,
        input_tags=_clean_strings(
            [part.strip() for part in (tags or "").replace("，", ",").split(",")],
            50,
        ),
        instruction=instruction,
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)
    start_background(run_ingest_job(job.id, user.id))
    return job


@router.get("/dashboard", response_model=DashboardOut)
async def dashboard(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DashboardOut:
    knowledge_conditions = [
        KnowledgeItem.user_id == user.id,
        KnowledgeItem.status == "approved",
        KnowledgeItem.deleted_at.is_(None),
    ]
    recent_items = list(
        (
            await db.scalars(
                select(KnowledgeItem)
                .where(*knowledge_conditions)
                .order_by(KnowledgeItem.updated_at.desc())
                .limit(5)
            )
        ).all()
    )
    pending_batches = list(
        (
            await db.scalars(
                select(IngestJob)
                .where(
                    IngestJob.user_id == user.id,
                    IngestJob.status == "pending_review",
                    _pending_drafts_exist(),
                )
                .order_by(IngestJob.created_at.desc())
                .limit(10)
            )
        ).all()
    )
    active_batches = list(
        (
            await db.scalars(
                select(IngestJob)
                .where(
                    IngestJob.user_id == user.id,
                    IngestJob.status.in_(["queued", "processing", "revising"]),
                )
                .order_by(IngestJob.created_at.desc())
                .limit(10)
            )
        ).all()
    )
    total_knowledge = await db.scalar(
        select(func.count()).select_from(KnowledgeItem).where(*knowledge_conditions)
    )
    question_count = await db.scalar(
        select(func.count())
        .select_from(KnowledgeQueryLink)
        .where(KnowledgeQueryLink.user_id == user.id)
    )
    pending_agent_actions = await db.scalar(
        select(func.count())
        .select_from(AgentAction)
        .where(
            AgentAction.user_id == user.id,
            AgentAction.status == "pending_confirmation",
        )
    )
    return DashboardOut(
        total_knowledge=int(total_knowledge or 0),
        question_count=int(question_count or 0),
        pending_agent_actions=int(pending_agent_actions or 0),
        pending_review=len(pending_batches),
        active_jobs=len(active_batches),
        recent_knowledge=await _knowledge_outputs(db, recent_items),
        pending_batches=[IngestJobOut.model_validate(job) for job in pending_batches],
        active_batch_list=[IngestJobOut.model_validate(job) for job in active_batches],
    )


@router.get("/jobs", response_model=list[IngestJobOut])
async def list_ingest_jobs(
    active_only: bool = True,
    status_filter: str | None = None,
    limit: int = Query(10, ge=1, le=50),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[IngestJob]:
    statement = select(IngestJob).where(IngestJob.user_id == user.id)
    if active_only:
        statement = statement.where(
            or_(
                IngestJob.status.in_(["queued", "processing", "revising"]),
                and_(
                    IngestJob.status == "pending_review",
                    _pending_drafts_exist(),
                ),
            )
        )
    if status_filter:
        statement = statement.where(IngestJob.status == status_filter)
        if status_filter == "pending_review":
            statement = statement.where(_pending_drafts_exist())
    return list(
        (
            await db.scalars(
                statement.order_by(IngestJob.created_at.desc()).limit(limit)
            )
        ).all()
    )


@router.get("/jobs/{job_id}", response_model=JobDetailOut)
async def get_job_detail(
    job_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> JobDetailOut:
    job = await _owned_job(db, job_id, user.id)
    drafts = list(
        (
            await db.scalars(
                select(KnowledgeItem)
                .where(
                    KnowledgeItem.user_id == user.id,
                    KnowledgeItem.source_job_id == job_id,
                    KnowledgeItem.status == "pending_review",
                    KnowledgeItem.deleted_at.is_(None),
                )
                .order_by(KnowledgeItem.id)
            )
        ).all()
    )
    if job.status == "pending_review" and not drafts:
        await _settle_review_job(db, job, user.id)
        await db.commit()
        await db.refresh(job)
    events = list(
        (
            await db.scalars(
                select(IngestJobEvent)
                .where(IngestJobEvent.job_id == job_id)
                .order_by(IngestJobEvent.id)
            )
        ).all()
    )
    return JobDetailOut(
        job=IngestJobOut.model_validate(job),
        drafts=await _knowledge_outputs(db, drafts),
        events=[IngestJobEventOut.model_validate(event) for event in events],
    )


@router.delete("/jobs/{job_id}/drafts/{knowledge_id}", response_model=IngestJobOut)
async def delete_review_draft(
    job_id: int,
    knowledge_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> IngestJob:
    job = await _owned_job(db, job_id, user.id)
    item = await db.get(KnowledgeItem, knowledge_id)
    if (
        not item
        or item.user_id != user.id
        or item.source_job_id != job.id
        or item.status != "pending_review"
        or item.deleted_at is not None
    ):
        raise HTTPException(status_code=404, detail="待审核条目不存在")

    item.deleted_at = utc_now()
    await _settle_review_job(db, job, user.id)
    await db.commit()
    await db.refresh(job)
    return job


@router.post("/jobs/{job_id}/drafts/delete", response_model=IngestJobOut)
async def delete_review_drafts(
    job_id: int,
    payload: ReviewDraftIdsInput,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> IngestJob:
    job = await _owned_job(db, job_id, user.id)
    if job.status != "pending_review":
        raise HTTPException(status_code=409, detail="当前批次不在待审核状态")
    knowledge_ids = set(payload.knowledge_ids)
    drafts = list(
        (
            await db.scalars(
                select(KnowledgeItem).where(
                    KnowledgeItem.user_id == user.id,
                    KnowledgeItem.source_job_id == job.id,
                    KnowledgeItem.id.in_(knowledge_ids),
                    KnowledgeItem.status == "pending_review",
                    KnowledgeItem.deleted_at.is_(None),
                )
            )
        ).all()
    )
    if not drafts:
        raise HTTPException(status_code=404, detail="待审核条目不存在")

    deleted_at = utc_now()
    for draft in drafts:
        draft.deleted_at = deleted_at
    await _settle_review_job(db, job, user.id)
    await db.commit()
    await db.refresh(job)
    return job


@router.patch(
    "/jobs/{job_id}/drafts/type",
    response_model=list[KnowledgeOut],
)
async def set_review_drafts_type(
    job_id: int,
    payload: ReviewDraftTypeInput,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[KnowledgeOut]:
    job = await _owned_job(db, job_id, user.id)
    if job.status != "pending_review":
        raise HTTPException(status_code=409, detail="当前批次不在待审核状态")
    await _type_for_user(db, payload.type_id, user.id)
    drafts = list(
        (
            await db.scalars(
                select(KnowledgeItem).where(
                    KnowledgeItem.user_id == user.id,
                    KnowledgeItem.source_job_id == job.id,
                    KnowledgeItem.id.in_(set(payload.knowledge_ids)),
                    KnowledgeItem.status == "pending_review",
                    KnowledgeItem.deleted_at.is_(None),
                )
            )
        ).all()
    )
    if not drafts:
        raise HTTPException(status_code=404, detail="待审核条目不存在")

    for draft in drafts:
        draft.type_id = payload.type_id
        draft.suggested_type_name = None
        draft.type_confidence = None
        draft.type_reason = None
    await db.commit()
    return await _knowledge_outputs(db, drafts)


@router.post("/jobs/{job_id}/approve-selected", response_model=IngestJobOut)
async def approve_review_drafts(
    job_id: int,
    payload: ReviewDraftIdsInput,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> IngestJob:
    job = await _owned_job(db, job_id, user.id)
    if job.status != "pending_review":
        raise HTTPException(status_code=409, detail="当前批次不在待审核状态")
    drafts = list(
        (
            await db.scalars(
                select(KnowledgeItem).where(
                    KnowledgeItem.user_id == user.id,
                    KnowledgeItem.source_job_id == job.id,
                    KnowledgeItem.id.in_(set(payload.knowledge_ids)),
                    KnowledgeItem.status == "pending_review",
                    KnowledgeItem.deleted_at.is_(None),
                )
            )
        ).all()
    )
    if not drafts:
        raise HTTPException(status_code=404, detail="待审核条目不存在")

    for item in drafts:
        if item.type_id is None and item.suggested_type_name:
            kind = await ensure_type(
                db,
                user.id,
                item.suggested_type_name,
                description=item.type_reason,
                created_by_ai=True,
            )
            if kind:
                item.type_id = kind.id
        item.status = "approved"
    await _settle_review_job(db, job, user.id)
    await db.commit()
    await db.refresh(job)
    start_background(embed_knowledge_items([item.id for item in drafts], user.id))
    return job


@router.get("/jobs/{job_id}/events")
async def job_events(
    job_id: int,
    after_event_id: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> EventSourceResponse:
    await _owned_job(db, job_id, user.id)
    return EventSourceResponse(stream_job_events(job_id, after_event_id))


@router.post("/jobs/{job_id}/revise", response_model=IngestJobOut)
async def revise_drafts(
    job_id: int,
    payload: RevisionRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> IngestJob:
    job = await _owned_job(db, job_id, user.id)
    if job.status not in {"pending_review", "revising"}:
        raise HTTPException(status_code=409, detail="当前任务不能修改")
    job.status = "revising"
    job.stage = "queued_for_revision"
    await db.commit()
    await db.refresh(job)
    start_background(
        run_revision_job(job.id, user.id, payload.instruction, payload.knowledge_ids)
    )
    return job


@router.post("/jobs/{job_id}/approve", response_model=IngestJobOut)
async def approve_job(
    job_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> IngestJob:
    job = await _owned_job(db, job_id, user.id)
    drafts = list(
        (
            await db.scalars(
                select(KnowledgeItem).where(
                    KnowledgeItem.user_id == user.id,
                    KnowledgeItem.source_job_id == job_id,
                    KnowledgeItem.status == "pending_review",
                    KnowledgeItem.deleted_at.is_(None),
                )
            )
        ).all()
    )
    if not drafts:
        raise HTTPException(status_code=409, detail="没有可审核的知识草稿")

    for item in drafts:
        if item.type_id is None and item.suggested_type_name:
            kind = await ensure_type(
                db,
                user.id,
                item.suggested_type_name,
                description=item.type_reason,
                created_by_ai=True,
            )
            if kind:
                item.type_id = kind.id
        item.status = "approved"
    await _settle_review_job(db, job, user.id)
    await db.commit()
    await db.refresh(job)
    start_background(embed_knowledge_items([item.id for item in drafts], user.id))
    return job


@router.get("", response_model=KnowledgeListOut)
async def list_knowledge(
    type_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    query: str | None = None,
    title_keyword: str | None = None,
    content_keyword: str | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> KnowledgeListOut:
    conditions = [
        KnowledgeItem.user_id == user.id,
        KnowledgeItem.status == "approved",
        KnowledgeItem.deleted_at.is_(None),
    ]
    if type_id is not None:
        await _type_for_user(db, type_id, user.id)
        conditions.append(KnowledgeItem.type_id == type_id)
    if date_from is not None:
        conditions.append(KnowledgeItem.created_at >= datetime.combine(date_from, time.min))
    if date_to is not None:
        conditions.append(
            KnowledgeItem.created_at
            < datetime.combine(date_to + timedelta(days=1), time.min)
        )
    question_match = select(KnowledgeQueryLink.id).where(
        KnowledgeQueryLink.entry_id == KnowledgeItem.id
    )
    tag_match = (
        select(KnowledgeEntryTag.entry_id)
        .join(KnowledgeTag, KnowledgeTag.id == KnowledgeEntryTag.tag_id)
        .where(
            KnowledgeEntryTag.entry_id == KnowledgeItem.id,
            KnowledgeTag.name.like(f"%{query or title_keyword or ''}%"),
        )
    )
    if query:
        normalized = normalize_text(query)
        conditions.append(
            or_(
                KnowledgeItem.title.like(f"%{query.strip()}%"),
                KnowledgeItem.content.like(f"%{query.strip()}%"),
                question_match.where(
                    KnowledgeQueryLink.normalized_question.like(f"%{normalized}%")
                ).exists(),
                tag_match.exists(),
            )
        )
    if title_keyword:
        normalized = normalize_text(title_keyword)
        conditions.append(
            or_(
                KnowledgeItem.title.like(f"%{title_keyword.strip()}%"),
                question_match.where(
                    KnowledgeQueryLink.normalized_question.like(f"%{normalized}%")
                ).exists(),
            )
        )
    if content_keyword:
        conditions.append(KnowledgeItem.content.like(f"%{content_keyword.strip()}%"))

    total = await db.scalar(
        select(func.count()).select_from(KnowledgeItem).where(*conditions)
    )
    items = list(
        (
            await db.scalars(
                select(KnowledgeItem)
                .where(*conditions)
                .order_by(KnowledgeItem.created_at.desc())
                .offset(offset)
                .limit(limit)
            )
        ).all()
    )
    return KnowledgeListOut(
        items=await _knowledge_outputs(db, items),
        total=int(total or 0),
        offset=offset,
        limit=limit,
    )


@router.post("/batch", response_model=BatchResultOut)
async def batch_update_knowledge(
    payload: KnowledgeBatchInput,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> BatchResultOut:
    if payload.action == "set_type":
        await _type_for_user(db, payload.type_id, user.id)
    items = list(
        (
            await db.scalars(
                select(KnowledgeItem).where(
                    KnowledgeItem.user_id == user.id,
                    KnowledgeItem.id.in_(set(payload.knowledge_ids)),
                    KnowledgeItem.status == "approved",
                    KnowledgeItem.deleted_at.is_(None),
                )
            )
        ).all()
    )
    if not items:
        raise HTTPException(status_code=404, detail="知识条目不存在")

    if payload.action == "delete":
        deleted_at = utc_now()
        for item in items:
            item.deleted_at = deleted_at
    else:
        for item in items:
            item.type_id = payload.type_id
            item.suggested_type_name = None
            item.type_confidence = None
            item.type_reason = None
    await db.commit()
    return BatchResultOut(updated=len(items))


@router.get("/{knowledge_id}", response_model=KnowledgeOut)
async def get_knowledge(
    knowledge_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> KnowledgeOut:
    item = await db.get(KnowledgeItem, knowledge_id)
    if not item or item.user_id != user.id or item.deleted_at is not None:
        raise HTTPException(status_code=404, detail="知识条目不存在")
    return (await _knowledge_outputs(db, [item]))[0]


@router.delete(
    "/query-links/{link_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_query_link(
    link_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    link = await db.get(KnowledgeQueryLink, link_id)
    if not link or link.user_id != user.id:
        raise HTTPException(status_code=404, detail="关联问题不存在")
    await db.delete(link)
    await db.commit()


@router.patch("/{knowledge_id}", response_model=KnowledgeOut)
async def update_knowledge(
    knowledge_id: int,
    payload: KnowledgeUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> KnowledgeOut:
    item = await db.get(KnowledgeItem, knowledge_id)
    if not item or item.user_id != user.id or item.deleted_at is not None:
        raise HTTPException(status_code=404, detail="知识条目不存在")

    updates = payload.model_dump(exclude_unset=True)
    if "type_id" in updates:
        await _type_for_user(db, updates["type_id"], user.id)

    tags = updates.pop("tags", None)
    content_changed = (
        "content" in updates
        or "title" in updates
        or tags is not None
    )
    for field, value in updates.items():
        if value is not None or field in {"type_id", "title", "summary"}:
            setattr(item, field, value)
    if item.type_id is not None:
        item.suggested_type_name = None
        item.type_confidence = None
        item.type_reason = None
    await _replace_tags(db, item.id, user.id, tags)
    if content_changed:
        item.embedding = None
    await db.commit()
    await db.refresh(item)
    if item.status == "approved" and content_changed:
        start_background(embed_knowledge_items([item.id], user.id))
    return (await _knowledge_outputs(db, [item]))[0]


@router.delete("/{knowledge_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_knowledge(
    knowledge_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    item = await db.get(KnowledgeItem, knowledge_id)
    if not item or item.user_id != user.id or item.deleted_at is not None:
        raise HTTPException(status_code=404, detail="知识条目不存在")
    item.deleted_at = utc_now()
    await db.commit()


def _cosine(left: list[float], right: list[float]) -> float:
    numerator = sum(a * b for a, b in zip(left, right, strict=False))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if not left_norm or not right_norm:
        return 0.0
    return numerator / (left_norm * right_norm)


@router.get("/{knowledge_id}/related", response_model=list[KnowledgeOut])
async def related_knowledge(
    knowledge_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[KnowledgeOut]:
    source = await db.get(KnowledgeItem, knowledge_id)
    if not source or source.user_id != user.id:
        raise HTTPException(status_code=404, detail="知识条目不存在")
    candidates = list(
        (
            await db.scalars(
                select(KnowledgeItem).where(
                    KnowledgeItem.user_id == user.id,
                    KnowledgeItem.status == "approved",
                    KnowledgeItem.deleted_at.is_(None),
                    KnowledgeItem.id != source.id,
                )
            )
        ).all()
    )
    if source.embedding:
        ranked = sorted(
            (
                (_cosine(source.embedding, item.embedding or []), item)
                for item in candidates
                if item.embedding
            ),
            key=lambda pair: pair[0],
            reverse=True,
        )
        related_items = [item for _, item in ranked[:5]]
        return await _knowledge_outputs(db, related_items)

    text_map = await _entry_search_text_map(db, [source, *candidates])
    source_text = text_map[source.id]
    terms = set(source_text)
    if not candidates:
        return []
    ranked = sorted(
        (
            (len(terms & set(text_map[item.id])), item)
            for item in candidates
        ),
        key=lambda pair: pair[0],
        reverse=True,
    )
    related_items = [item for score, item in ranked if score > 0][:5]
    return await _knowledge_outputs(db, related_items)
