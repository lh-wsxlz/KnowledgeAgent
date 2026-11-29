from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.database import get_db
from app.models.knowledge import IngestJob, KnowledgeItem, Notification
from app.models.users import User
from app.schemas.knowledge import NotificationOut


router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=list[NotificationOut])
async def list_notifications(
    unread_only: bool = False,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[Notification]:
    statement = select(Notification).where(Notification.user_id == user.id)
    if unread_only:
        statement = statement.where(Notification.is_read.is_(False))
    notifications = list(
        (
            await db.scalars(
                statement.order_by(Notification.created_at.desc()).limit(30)
            )
        ).all()
    )
    review_job_ids = {
        item.related_id
        for item in notifications
        if item.kind == "knowledge_review"
        and item.related_id is not None
        and not item.is_read
    }
    if review_job_ids:
        pending_exists = exists(
            select(KnowledgeItem.id).where(
                KnowledgeItem.source_job_id == IngestJob.id,
                KnowledgeItem.user_id == user.id,
                KnowledgeItem.status == "pending_review",
                KnowledgeItem.deleted_at.is_(None),
            )
        )
        pending_job_ids = set(
            (
                await db.scalars(
                    select(IngestJob.id).where(
                        IngestJob.user_id == user.id,
                        IngestJob.id.in_(review_job_ids),
                        IngestJob.status == "pending_review",
                        pending_exists,
                    )
                )
            ).all()
        )
        changed = False
        for notification in notifications:
            if (
                notification.kind == "knowledge_review"
                and notification.related_id not in pending_job_ids
                and not notification.is_read
            ):
                notification.is_read = True
                changed = True
        if changed:
            await db.commit()
    return notifications


@router.patch("/{notification_id}/read", response_model=NotificationOut)
async def mark_notification_read(
    notification_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Notification:
    notification = await db.get(Notification, notification_id)
    if not notification or notification.user_id != user.id:
        raise HTTPException(status_code=404, detail="通知不存在")
    notification.is_read = True
    await db.commit()
    await db.refresh(notification)
    return notification
