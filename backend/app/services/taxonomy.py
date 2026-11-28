import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.knowledge import KnowledgeType


def normalize_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).strip().lower()
    return re.sub(r"\s+", "", normalized)


def normalize_type_name(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).strip()
    normalized = re.sub(r"[/\\]+", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized[:50]


async def list_types(db: AsyncSession, user_id: int) -> list[KnowledgeType]:
    return list(
        (
            await db.scalars(
                select(KnowledgeType)
                .where(KnowledgeType.user_id == user_id)
                .order_by(KnowledgeType.name)
            )
        ).all()
    )


async def get_owned_type(
    db: AsyncSession,
    user_id: int,
    type_id: int,
) -> KnowledgeType | None:
    kind = await db.get(KnowledgeType, type_id)
    return kind if kind and kind.user_id == user_id else None


async def ensure_type(
    db: AsyncSession,
    user_id: int,
    raw_name: str,
    *,
    description: str | None = None,
    created_by_ai: bool = False,
) -> KnowledgeType | None:
    name = normalize_type_name(raw_name)
    if not name:
        return None
    normalized_name = normalize_text(name)
    kind = await db.scalar(
        select(KnowledgeType).where(
            KnowledgeType.user_id == user_id,
            KnowledgeType.normalized_name == normalized_name,
        )
    )
    if not kind:
        kind = KnowledgeType(
            user_id=user_id,
            name=name,
            normalized_name=normalized_name,
            description=description,
            created_by_ai=created_by_ai,
        )
        db.add(kind)
    await db.flush()
    return kind


def type_option(kind: KnowledgeType) -> dict:
    return {
        "id": kind.id,
        "name": kind.name,
        "description": kind.description,
    }
