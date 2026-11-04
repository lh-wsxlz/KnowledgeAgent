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
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.api.deps import get_current_user
from app.config import settings
from app.database import get_db
from app.models.knowledge import (
    IngestJob,
    IngestJobEvent,
    KnowledgeCategory,
    KnowledgeItem,
    KnowledgeType,
)
from app.models.users import User, utc_now
from app.schemas.knowledge import (
    CategoryCreate,
    CategoryOut,
    IngestJobOut,
    IngestJobEventOut,
    JobDetailOut,
    KnowledgeListOut,
    KnowledgeOut,
    KnowledgeTypeCreate,
    KnowledgeTypeOut,
    KnowledgeUpdate,
    RevisionRequest,
    TextIngestInput,
)
from app.services.events import stream_job_events
from app.services.files import SUPPORTED_SUFFIXES
from app.services.knowledge_pipeline import (
    embed_knowledge_items,
    run_ingest_job,
    run_revision_job,
    start_background,
)


router = APIRouter(prefix="/knowledge", tags=["knowledge"])


async def _category_for_user(
    db: AsyncSession,
    category_id: int | None,
    user_id: int,
) -> KnowledgeCategory | None:
    if category_id is None:
        return None
    category = await db.get(KnowledgeCategory, category_id)
    if not category or category.user_id != user_id:
        raise HTTPException(status_code=404, detail="类别不存在")
    return category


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


@router.get("/categories", response_model=list[CategoryOut])
async def list_categories(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[KnowledgeCategory]:
    return list(
        (
            await db.scalars(
                select(KnowledgeCategory)
                .where(KnowledgeCategory.user_id == user.id)
                .order_by(KnowledgeCategory.name)
            )
        ).all()
    )


@router.post(
    "/categories",
    response_model=CategoryOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_category(
    payload: CategoryCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> KnowledgeCategory:
    category = KnowledgeCategory(user_id=user.id, name=payload.name.strip())
    db.add(category)
    try:
        await db.commit()
        await db.refresh(category)
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="类别已存在")
    return category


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
    kind = KnowledgeType(
        user_id=user.id,
        name=payload.name.strip(),
        created_by_ai=False,
    )
    db.add(kind)
    try:
        await db.commit()
        await db.refresh(kind)
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="知识类型已存在")
    return kind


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
    await _category_for_user(db, payload.category_id, user.id)
    job = IngestJob(
        user_id=user.id,
        category_id=payload.category_id,
        kind="text",
        input_text=payload.content,
        title_hint=payload.title,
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
    category_id: int | None = Form(default=None),
    instruction: str | None = Form(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> IngestJob:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise HTTPException(status_code=400, detail="仅支持 PDF、DOCX 和 TXT 文件")
    await _category_for_user(db, category_id, user.id)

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
        category_id=category_id,
        kind="file",
        original_name=file.filename,
        mime_type=file.content_type,
        stored_path=str(stored_path),
        title_hint=title,
        instruction=instruction,
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)
    start_background(run_ingest_job(job.id, user.id))
    return job


@router.get("/jobs", response_model=list[IngestJobOut])
async def list_ingest_jobs(
    active_only: bool = True,
    limit: int = Query(10, ge=1, le=50),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[IngestJob]:
    statement = select(IngestJob).where(IngestJob.user_id == user.id)
    if active_only:
        statement = statement.where(
            IngestJob.status.in_(
                ["queued", "processing", "revising", "pending_review"]
            )
        )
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
                )
                .order_by(KnowledgeItem.id)
            )
        ).all()
    )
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
        drafts=[KnowledgeOut.model_validate(item) for item in drafts],
        events=[IngestJobEventOut.model_validate(event) for event in events],
    )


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
                )
            )
        ).all()
    )
    if not drafts:
        raise HTTPException(status_code=409, detail="没有可审核的知识草稿")

    for item in drafts:
        item.status = "approved"
    job.status = "completed"
    job.stage = "completed"
    job.progress = 100
    job.completed_at = utc_now()
    await db.commit()
    await db.refresh(job)
    start_background(embed_knowledge_items([item.id for item in drafts], user.id))
    return job


@router.get("", response_model=KnowledgeListOut)
async def list_knowledge(
    category_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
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
    if category_id is not None:
        conditions.append(KnowledgeItem.category_id == category_id)
    if date_from is not None:
        conditions.append(KnowledgeItem.created_at >= datetime.combine(date_from, time.min))
    if date_to is not None:
        conditions.append(
            KnowledgeItem.created_at
            < datetime.combine(date_to + timedelta(days=1), time.min)
        )
    if title_keyword:
        conditions.append(KnowledgeItem.title.like(f"%{title_keyword.strip()}%"))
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
        items=[KnowledgeOut.model_validate(item) for item in items],
        total=int(total or 0),
        offset=offset,
        limit=limit,
    )


@router.get("/{knowledge_id}", response_model=KnowledgeOut)
async def get_knowledge(
    knowledge_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> KnowledgeItem:
    item = await db.get(KnowledgeItem, knowledge_id)
    if not item or item.user_id != user.id or item.deleted_at is not None:
        raise HTTPException(status_code=404, detail="知识条目不存在")
    return item


@router.patch("/{knowledge_id}", response_model=KnowledgeOut)
async def update_knowledge(
    knowledge_id: int,
    payload: KnowledgeUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> KnowledgeItem:
    item = await db.get(KnowledgeItem, knowledge_id)
    if not item or item.user_id != user.id or item.deleted_at is not None:
        raise HTTPException(status_code=404, detail="知识条目不存在")

    updates = payload.model_dump(exclude_unset=True)
    if "category_id" in updates:
        await _category_for_user(db, updates["category_id"], user.id)
    if "type_id" in updates:
        await _type_for_user(db, updates["type_id"], user.id)

    content_changed = "title" in updates or "content" in updates
    for field, value in updates.items():
        if value is not None or field in {"category_id", "type_id"}:
            setattr(item, field, value)
    if content_changed:
        item.embedding = None
    await db.commit()
    await db.refresh(item)
    if item.status == "approved" and content_changed:
        start_background(embed_knowledge_items([item.id], user.id))
    return item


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
) -> list[KnowledgeItem]:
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
        return [item for _, item in ranked[:5]]

    terms = set(source.title) | set(source.content)
    ranked = sorted(
        (
            (len(terms & (set(item.title) | set(item.content))), item)
            for item in candidates
        ),
        key=lambda pair: pair[0],
        reverse=True,
    )
    return [item for score, item in ranked if score > 0][:5]
