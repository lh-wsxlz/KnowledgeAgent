"""flatten knowledge types

Revision ID: 1d14beb40621
Revises: a4a256b36c9b
Create Date: 2026-11-26 14:48:34.932189

"""

import json
import re
import unicodedata
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "1d14beb40621"
down_revision: Union[str, Sequence[str], None] = "a4a256b36c9b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _normalize(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).strip().lower()
    return re.sub(r"\s+", "", normalized)


def _json_list(value: object) -> list[object]:
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            return []
    return []


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    def has_column(table: str, column: str) -> bool:
        return column in {item["name"] for item in inspector.get_columns(table)}

    def has_index(table: str, index: str) -> bool:
        return index in {item["name"] for item in inspector.get_indexes(table)}

    if not has_column("chat_sessions", "deleted_at"):
        op.add_column(
            "chat_sessions",
            sa.Column("deleted_at", sa.DateTime(), nullable=True),
        )
    if not has_index("chat_sessions", "ix_chat_sessions_deleted_at"):
        op.create_index(
            op.f("ix_chat_sessions_deleted_at"),
            "chat_sessions",
            ["deleted_at"],
            unique=False,
        )
    if not has_column("knowledge_items", "suggested_type_name"):
        op.add_column(
            "knowledge_items",
            sa.Column("suggested_type_name", sa.String(length=50), nullable=True),
        )

    suggested_rows = bind.execute(
        sa.text(
            "SELECT id, suggested_type_path FROM knowledge_items "
            "WHERE suggested_type_path IS NOT NULL"
        )
    )
    for row in suggested_rows:
        path = _json_list(row.suggested_type_path)
        if path:
            bind.execute(
                sa.text(
                    "UPDATE knowledge_items SET suggested_type_name=:name WHERE id=:id"
                ),
                {"name": str(path[-1])[:50], "id": row.id},
            )

    type_rows = list(
        bind.execute(
            sa.text(
                "SELECT id, user_id, parent_id, name, path, normalized_name "
                "FROM knowledge_types"
            )
        )
    )
    types = {row.id: row for row in type_rows}

    def root_for(row: object) -> object:
        current = row
        seen: set[int] = set()
        while current.parent_id and current.parent_id in types:
            if current.id in seen:
                break
            seen.add(current.id)
            current = types[current.parent_id]
        return current

    roots = [row for row in type_rows if row.parent_id is None]
    canonical_roots: dict[tuple[int, str], object] = {}
    for row in sorted(roots, key=lambda item: item.id):
        key = (row.user_id, _normalize(row.path or row.name))
        canonical_roots.setdefault(key, row)

    def canonical_root(row: object) -> object:
        root = root_for(row)
        return canonical_roots[(root.user_id, _normalize(root.path or root.name))]

    for row in type_rows:
        if row.parent_id is None:
            continue
        target = canonical_root(row)
        entry_ids = [
            item.id
            for item in bind.execute(
                sa.text(
                    "SELECT id FROM knowledge_items "
                    "WHERE user_id=:user_id AND type_id=:type_id"
                ),
                {"user_id": row.user_id, "type_id": row.id},
            )
        ]
        if not entry_ids:
            continue
        tag_name = (row.path or row.name)[:50]
        tag_id = bind.execute(
            sa.text(
                "SELECT id FROM knowledge_tags "
                "WHERE user_id=:user_id AND name=:name LIMIT 1"
            ),
            {"user_id": row.user_id, "name": tag_name},
        ).scalar()
        if tag_id is None:
            tag_id = bind.execute(
                sa.text(
                    "INSERT INTO knowledge_tags (user_id, name, created_at) "
                    "VALUES (:user_id, :name, NOW())"
                ),
                {"user_id": row.user_id, "name": tag_name},
            ).lastrowid
        for entry_id in entry_ids:
            bind.execute(
                sa.text(
                    "INSERT IGNORE INTO knowledge_entry_tags (entry_id, tag_id) "
                    "VALUES (:entry_id, :tag_id)"
                ),
                {"entry_id": entry_id, "tag_id": tag_id},
            )
            bind.execute(
                sa.text("UPDATE knowledge_items SET type_id=:type_id WHERE id=:entry_id"),
                {"type_id": target.id, "entry_id": entry_id},
            )

    for row in type_rows:
        target = canonical_root(row)
        if target.id != row.id:
            bind.execute(
                sa.text(
                    "UPDATE knowledge_items SET type_id=:target_id "
                    "WHERE type_id=:source_id"
                ),
                {"target_id": target.id, "source_id": row.id},
            )

    keep_ids = {root.id for root in canonical_roots.values()}
    remove_ids = [row.id for row in type_rows if row.id not in keep_ids]
    if remove_ids:
        bind.execute(
            sa.text("DELETE FROM knowledge_types WHERE id IN :ids").bindparams(
                sa.bindparam("ids", expanding=True)
            ),
            {"ids": remove_ids},
        )

    foreign_keys = {
        item["name"] for item in inspector.get_foreign_keys("knowledge_types")
    }
    if "fk_knowledge_types_parent" in foreign_keys:
        op.drop_constraint(
            "fk_knowledge_types_parent",
            "knowledge_types",
            type_="foreignkey",
        )
    for index_name in ("ix_knowledge_types_parent_id", "ix_knowledge_types_path"):
        if has_index("knowledge_types", index_name):
            op.drop_index(index_name, table_name="knowledge_types")
    if has_index("knowledge_types", "uq_knowledge_type_user_path"):
        op.drop_index("uq_knowledge_type_user_path", table_name="knowledge_types")
    for column_name in ("depth", "path", "parent_id"):
        if has_column("knowledge_types", column_name):
            op.drop_column("knowledge_types", column_name)
    if not has_index("knowledge_types", "uq_knowledge_type_user_name"):
        op.create_unique_constraint(
            "uq_knowledge_type_user_name",
            "knowledge_types",
            ["user_id", "normalized_name"],
        )
    if has_column("knowledge_items", "suggested_type_path"):
        op.drop_column("knowledge_items", "suggested_type_path")


def downgrade() -> None:
    bind = op.get_bind()
    op.add_column(
        "knowledge_items",
        sa.Column("suggested_type_path", sa.JSON(), nullable=True),
    )
    bind.execute(
        sa.text(
            "UPDATE knowledge_items SET suggested_type_path="
            "JSON_ARRAY(suggested_type_name) "
            "WHERE suggested_type_name IS NOT NULL"
        )
    )
    op.add_column(
        "knowledge_types",
        sa.Column("parent_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "knowledge_types",
        sa.Column("path", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "knowledge_types",
        sa.Column("depth", sa.Integer(), nullable=False, server_default="0"),
    )
    bind.execute(sa.text("UPDATE knowledge_types SET path=name"))
    op.alter_column(
        "knowledge_types",
        "path",
        existing_type=sa.String(length=255),
        nullable=False,
    )
    op.drop_constraint("uq_knowledge_type_user_name", "knowledge_types", type_="unique")
    op.create_index(
        "uq_knowledge_type_user_path",
        "knowledge_types",
        ["user_id", "path"],
        unique=True,
    )
    op.create_index("ix_knowledge_types_path", "knowledge_types", ["path"])
    op.create_index("ix_knowledge_types_parent_id", "knowledge_types", ["parent_id"])
    op.create_foreign_key(
        "fk_knowledge_types_parent",
        "knowledge_types",
        "knowledge_types",
        ["parent_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.drop_column("knowledge_items", "suggested_type_name")
    op.drop_index(op.f("ix_chat_sessions_deleted_at"), table_name="chat_sessions")
    op.drop_column("chat_sessions", "deleted_at")
