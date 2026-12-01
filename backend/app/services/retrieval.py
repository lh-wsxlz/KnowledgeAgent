import math

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import async_session
from app.models.knowledge import (
    KnowledgeEntryTag,
    KnowledgeItem,
    KnowledgeQueryLink,
    KnowledgeTag,
)


def cosine_similarity(left: list[float], right: list[float]) -> float:
    numerator = sum(a * b for a, b in zip(left, right, strict=False))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if not left_norm or not right_norm:
        return 0.0
    return numerator / (left_norm * right_norm)


async def build_entry_search_text_map(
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


async def load_entry_search_text_map(item_ids: list[int]) -> dict[int, str]:
    if not item_ids:
        return {}
    async with async_session() as db:
        items = list(
            (
                await db.scalars(
                    select(KnowledgeItem).where(KnowledgeItem.id.in_(item_ids))
                )
            ).all()
        )
        return await build_entry_search_text_map(db, items)

