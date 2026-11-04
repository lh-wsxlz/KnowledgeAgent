from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_admin
from app.database import get_db
from app.models.knowledge import IngestJob, KnowledgeItem
from app.models.users import User


router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/overview")
async def overview(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    return {
        "users": int(await db.scalar(select(func.count()).select_from(User)) or 0),
        "active_users": int(
            await db.scalar(
                select(func.count()).select_from(User).where(User.is_active.is_(True))
            )
            or 0
        ),
        "approved_knowledge": int(
            await db.scalar(
                select(func.count())
                .select_from(KnowledgeItem)
                .where(
                    KnowledgeItem.status == "approved",
                    KnowledgeItem.deleted_at.is_(None),
                )
            )
            or 0
        ),
        "pending_jobs": int(
            await db.scalar(
                select(func.count())
                .select_from(IngestJob)
                .where(IngestJob.status.in_(["queued", "processing", "revising"]))
            )
            or 0
        ),
    }


@router.get("/jobs")
async def recent_jobs(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    jobs = list(
        (
            await db.scalars(
                select(IngestJob).order_by(IngestJob.created_at.desc()).limit(30)
            )
        ).all()
    )
    return [
        {
            "id": job.id,
            "user_id": job.user_id,
            "kind": job.kind,
            "original_name": job.original_name,
            "status": job.status,
            "stage": job.stage,
            "progress": job.progress,
            "created_at": job.created_at,
            "completed_at": job.completed_at,
        }
        for job in jobs
    ]
