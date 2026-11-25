import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.knowledge import KnowledgeType


MAX_TYPE_DEPTH = 3


def normalize_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).strip().lower()
    return re.sub(r"\s+", "", normalized)


def normalize_type_name(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).strip()
    normalized = re.sub(r"[/\\]+", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized[:50]


async def list_root_types(db: AsyncSession, user_id: int) -> list[KnowledgeType]:
    return list(
        (
            await db.scalars(
                select(KnowledgeType)
                .where(
                    KnowledgeType.user_id == user_id,
                    KnowledgeType.parent_id.is_(None),
                )
                .order_by(KnowledgeType.path)
            )
        ).all()
    )


async def list_child_types(
    db: AsyncSession,
    user_id: int,
    parent_id: int,
) -> list[KnowledgeType]:
    return list(
        (
            await db.scalars(
                select(KnowledgeType)
                .where(
                    KnowledgeType.user_id == user_id,
                    KnowledgeType.parent_id == parent_id,
                )
                .order_by(KnowledgeType.path)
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


async def ensure_type_path(
    db: AsyncSession,
    user_id: int,
    path: list[str],
    *,
    description: str | None = None,
    created_by_ai: bool = False,
) -> KnowledgeType | None:
    parent: KnowledgeType | None = None
    for depth, raw_name in enumerate(path[:MAX_TYPE_DEPTH]):
        name = normalize_type_name(raw_name)
        if not name:
            continue
        child_path = f"{parent.path}/{name}" if parent else name
        kind = await db.scalar(
            select(KnowledgeType).where(
                KnowledgeType.user_id == user_id,
                KnowledgeType.path == child_path,
            )
        )
        if not kind:
            kind = KnowledgeType(
                user_id=user_id,
                parent_id=parent.id if parent else None,
                name=name,
                normalized_name=normalize_text(name),
                path=child_path,
                description=description if depth == len(path) - 1 else None,
                depth=depth,
                created_by_ai=created_by_ai,
            )
            db.add(kind)
            await db.flush()
        parent = kind
    return parent


async def move_type_node(
    db: AsyncSession,
    user_id: int,
    kind: KnowledgeType,
    *,
    parent: KnowledgeType | None,
    new_name: str,
) -> KnowledgeType:
    if parent and (parent.id == kind.id or parent.path.startswith(f"{kind.path}/")):
        raise ValueError("不能把类型移动到自身或子类型下")
    normalized_name = normalize_type_name(new_name)
    if not normalized_name:
        raise ValueError("类型名称不能为空")
    new_path = f"{parent.path}/{normalized_name}" if parent else normalized_name
    new_depth = parent.depth + 1 if parent else 0
    descendants = list(
        (
            await db.scalars(
                select(KnowledgeType)
                .where(
                    KnowledgeType.user_id == user_id,
                    KnowledgeType.path.like(f"{kind.path}/%"),
                )
                .order_by(KnowledgeType.depth, KnowledgeType.id)
            )
        ).all()
    )
    if descendants and max(item.depth for item in descendants) - kind.depth + new_depth >= MAX_TYPE_DEPTH:
        raise ValueError(f"类型最多支持 {MAX_TYPE_DEPTH} 层")

    planned: list[tuple[KnowledgeType, str, int]] = [(kind, new_path, new_depth)]
    for descendant in descendants:
        suffix = descendant.path[len(kind.path) :]
        planned.append(
            (
                descendant,
                f"{new_path}{suffix}",
                new_depth + descendant.depth - kind.depth,
            )
        )
    subtree_paths = {path for _, path, _ in planned}
    conflict = await db.scalar(
        select(KnowledgeType.id).where(
            KnowledgeType.user_id == user_id,
            KnowledgeType.path.in_(subtree_paths),
            KnowledgeType.id.not_in([item.id for item, _, _ in planned]),
        ).limit(1)
    )
    if conflict:
        raise ValueError("目标路径已存在")

    kind.parent_id = parent.id if parent else None
    kind.name = normalized_name
    kind.normalized_name = normalize_text(normalized_name)
    for node, path, depth in planned:
        node.path = path
        node.depth = depth
        if node.id == kind.id:
            node.parent_id = parent.id if parent else None
    await db.flush()
    return kind


def type_option(kind: KnowledgeType) -> dict:
    return {
        "id": kind.id,
        "path": kind.path,
        "description": kind.description,
    }
