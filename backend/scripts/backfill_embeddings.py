import argparse
import asyncio
import logging

from sqlalchemy import select

from app.database import async_session, engine, init_db
from app.models.knowledge import (
    KnowledgeEntryTag,
    KnowledgeItem,
    KnowledgeTag,
)
from app.services.ai_client import close_client, embed_texts


logger = logging.getLogger(__name__)


async def run_backfill(
    *,
    batch_size: int,
    user_id: int | None,
    force: bool,
    dry_run: bool,
) -> int:
    await init_db()
    conditions = [
        KnowledgeItem.status == "approved",
        KnowledgeItem.deleted_at.is_(None),
    ]
    if user_id is not None:
        conditions.append(KnowledgeItem.user_id == user_id)
    if not force:
        conditions.append(KnowledgeItem.embedding.is_(None))

    async with async_session() as db:
        item_ids = list(
            (
                await db.scalars(
                    select(KnowledgeItem.id)
                    .where(*conditions)
                    .order_by(KnowledgeItem.id)
                )
            ).all()
        )

    if dry_run:
        print(f"待回填知识：{len(item_ids)} 条")
        return 0

    updated = 0
    failed = 0
    for start in range(0, len(item_ids), batch_size):
        batch_ids = item_ids[start : start + batch_size]
        async with async_session() as db:
            items = list(
                (
                    await db.scalars(
                        select(KnowledgeItem).where(
                            KnowledgeItem.id.in_(batch_ids)
                        )
                    )
                ).all()
            )
            entry_tags = list(
                (
                    await db.execute(
                        select(
                            KnowledgeEntryTag.entry_id,
                            KnowledgeTag.name,
                        )
                        .join(
                            KnowledgeTag,
                            KnowledgeTag.id == KnowledgeEntryTag.tag_id,
                        )
                        .where(KnowledgeEntryTag.entry_id.in_(batch_ids))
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
                if len(vectors) != len(items):
                    raise RuntimeError(
                        f"Embedding 数量不一致：{len(vectors)} != {len(items)}"
                    )
            except Exception as exc:
                failed += len(items)
                logger.error(
                    "Embedding batch %s-%s failed: %s",
                    batch_ids[0],
                    batch_ids[-1],
                    exc,
                )
                continue

            for item, vector in zip(items, vectors, strict=True):
                item.embedding = vector
            await db.commit()
            updated += len(items)
            print(
                f"已回填 {updated}/{len(item_ids)} 条"
                f"（当前批次 {batch_ids[0]}-{batch_ids[-1]}）"
            )

    print(f"回填完成：成功 {updated}，失败 {failed}")
    return 1 if failed else 0


async def main() -> None:
    parser = argparse.ArgumentParser(
        description="为已审核知识补齐 Embedding",
    )
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--user-id", type=int)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO)
    try:
        exit_code = await run_backfill(
            batch_size=max(1, args.batch_size),
            user_id=args.user_id,
            force=args.force,
            dry_run=args.dry_run,
        )
    finally:
        await close_client()
        await engine.dispose()
    raise SystemExit(exit_code)


if __name__ == "__main__":
    asyncio.run(main())
