"""replace categories with type tree and aliases

Revision ID: 9e1474dc22d8
Revises: 87f9f657b3e4
Create Date: 2026-11-08 19:35:47.585920
"""

import re
import unicodedata
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "9e1474dc22d8"
down_revision: Union[str, Sequence[str], None] = "87f9f657b3e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _normalize_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).strip().lower()
    return re.sub(r"\s+", "", normalized)


def _segments(value: str) -> list[str]:
    normalized = value.replace("\\", "/").replace(">", "/")
    return [
        part.strip()[:50]
        for part in normalized.split("/")
        if part.strip()
    ]


def _drop_category_foreign_keys(bind) -> None:
    inspector = sa.inspect(bind)
    for table in ("ingest_jobs", "knowledge_items"):
        for fk in inspector.get_foreign_keys(table):
            if fk.get("referred_table") == "knowledge_categories":
                op.drop_constraint(fk["name"], table, type_="foreignkey")


def upgrade() -> None:
    bind = op.get_bind()
    op.add_column("ingest_jobs", sa.Column("input_aliases", sa.JSON(), nullable=True))
    op.add_column(
        "knowledge_items",
        sa.Column("content_format", sa.String(20), server_default="mixed", nullable=False),
    )
    op.add_column("knowledge_items", sa.Column("summary", sa.Text(), nullable=True))
    op.add_column("knowledge_types", sa.Column("parent_id", sa.Integer(), nullable=True))
    op.add_column("knowledge_types", sa.Column("path", sa.String(255), nullable=True))
    op.add_column("knowledge_types", sa.Column("normalized_name", sa.String(50), nullable=True))
    op.add_column("knowledge_types", sa.Column("description", sa.Text(), nullable=True))
    op.add_column("knowledge_types", sa.Column("depth", sa.Integer(), nullable=True))

    type_indexes = {item["name"] for item in sa.inspect(bind).get_indexes("knowledge_types")}
    if "uq_knowledge_type_user_name" in type_indexes:
        op.drop_index("uq_knowledge_type_user_name", table_name="knowledge_types")

    op.create_table(
        "knowledge_aliases",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("entry_id", sa.Integer(), nullable=False),
        sa.Column("text", sa.String(255), nullable=False),
        sa.Column("normalized_text", sa.String(255), nullable=False),
        sa.Column("alias_type", sa.String(30), nullable=False),
        sa.Column("embedding", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["entry_id"], ["knowledge_items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_knowledge_aliases_entry_id", "knowledge_aliases", ["entry_id"])
    op.create_index(
        "ix_knowledge_aliases_normalized_text",
        "knowledge_aliases",
        ["normalized_text"],
    )
    op.create_index("ix_knowledge_aliases_user_id", "knowledge_aliases", ["user_id"])

    categories = {
        row.id: row.name
        for row in bind.execute(
            sa.text("SELECT id, name FROM knowledge_categories")
        )
    }
    old_types = list(
        bind.execute(
            sa.text(
                "SELECT id, user_id, name, created_by_ai "
                "FROM knowledge_types"
            )
        )
    )
    old_type_map = {
        row.id: (row.user_id, _segments(row.name), row.created_by_ai)
        for row in old_types
    }
    old_type_ids = [row.id for row in old_types]

    def ensure_type(user_id: int, path_segments: list[str], created_by_ai: bool = True) -> int:
        parent_id = None
        current_segments: list[str] = []
        leaf_id = None
        for depth, segment in enumerate(path_segments[:3]):
            current_segments.append(segment)
            path = "/".join(current_segments)
            row = bind.execute(
                sa.text(
                    "SELECT id FROM knowledge_types "
                    "WHERE user_id=:user_id AND path=:path LIMIT 1"
                ),
                {"user_id": user_id, "path": path},
            ).first()
            if row:
                leaf_id = row.id
                parent_id = row.id
                continue
            result = bind.execute(
                sa.text(
                    "INSERT INTO knowledge_types "
                    "(user_id, parent_id, name, path, normalized_name, description, "
                    "depth, created_by_ai, created_at) "
                    "VALUES (:user_id, :parent_id, :name, :path, :normalized_name, "
                    "NULL, :depth, :created_by_ai, NOW())"
                ),
                {
                    "user_id": user_id,
                    "parent_id": parent_id,
                    "name": segment,
                    "path": path,
                    "normalized_name": _normalize_text(segment),
                    "depth": depth,
                    "created_by_ai": created_by_ai,
                },
            )
            leaf_id = result.lastrowid
            parent_id = leaf_id
        return int(leaf_id)

    items = list(
        bind.execute(
            sa.text(
                "SELECT id, user_id, category_id, type_id, title "
                "FROM knowledge_items"
            )
        )
    )
    for item in items:
        category_name = categories.get(item.category_id)
        type_info = old_type_map.get(item.type_id)
        segments: list[str] = []
        created_by_ai = True
        if type_info:
            _, segments, created_by_ai = type_info
        if category_name and (
            not segments or segments[0].casefold() != category_name.casefold()
        ):
            segments = [category_name, *segments]
        if not segments and category_name:
            segments = [category_name]
        if segments:
            new_type_id = ensure_type(item.user_id, segments, created_by_ai)
            bind.execute(
                sa.text("UPDATE knowledge_items SET type_id=:type_id WHERE id=:id"),
                {"type_id": new_type_id, "id": item.id},
            )
        alias_text = (item.title or "").strip() or f"知识 {item.id}"
        bind.execute(
            sa.text(
                "INSERT INTO knowledge_aliases "
                "(user_id, entry_id, text, normalized_text, alias_type, embedding, created_at) "
                "VALUES (:user_id, :entry_id, :text, :normalized_text, 'title', NULL, NOW())"
            ),
            {
                "user_id": item.user_id,
                "entry_id": item.id,
                "text": alias_text[:255],
                "normalized_text": _normalize_text(alias_text),
            },
        )

    if old_type_ids:
        bind.execute(
            sa.text("DELETE FROM knowledge_types WHERE id IN :ids").bindparams(
                sa.bindparam("ids", expanding=True)
            ),
            {"ids": old_type_ids},
        )

    _drop_category_foreign_keys(bind)
    op.drop_index("ix_knowledge_items_category_id", table_name="knowledge_items")
    op.drop_column("knowledge_items", "category_id")
    op.drop_column("knowledge_items", "title")
    op.drop_column("ingest_jobs", "category_id")
    op.drop_table("knowledge_categories")

    op.alter_column(
        "knowledge_types",
        "path",
        existing_type=sa.String(255),
        nullable=False,
    )
    op.alter_column(
        "knowledge_types",
        "normalized_name",
        existing_type=sa.String(50),
        nullable=False,
    )
    op.alter_column(
        "knowledge_types",
        "depth",
        existing_type=sa.Integer(),
        nullable=False,
        server_default="0",
    )
    op.create_index("ix_knowledge_types_parent_id", "knowledge_types", ["parent_id"])
    op.create_index("ix_knowledge_types_path", "knowledge_types", ["path"])
    op.create_unique_constraint(
        "uq_knowledge_type_user_path",
        "knowledge_types",
        ["user_id", "path"],
    )
    op.create_foreign_key(
        "fk_knowledge_types_parent",
        "knowledge_types",
        "knowledge_types",
        ["parent_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint("fk_knowledge_types_parent", "knowledge_types", type_="foreignkey")
    op.drop_constraint("uq_knowledge_type_user_path", "knowledge_types", type_="unique")
    op.drop_index("ix_knowledge_types_path", table_name="knowledge_types")
    op.drop_index("ix_knowledge_types_parent_id", table_name="knowledge_types")
    op.create_index(
        "uq_knowledge_type_user_name",
        "knowledge_types",
        ["user_id", "name"],
        unique=True,
    )
    op.execute("UPDATE knowledge_types SET name=path, parent_id=NULL")
    op.drop_column("knowledge_types", "depth")
    op.drop_column("knowledge_types", "description")
    op.drop_column("knowledge_types", "normalized_name")
    op.drop_column("knowledge_types", "path")
    op.drop_column("knowledge_types", "parent_id")

    op.create_table(
        "knowledge_categories",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(50), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "name", name="uq_knowledge_category_user_name"),
    )
    op.add_column("knowledge_items", sa.Column("title", sa.String(255), nullable=True))
    op.add_column("knowledge_items", sa.Column("category_id", sa.Integer(), nullable=True))
    op.execute(
        "UPDATE knowledge_items k SET title=("
        "SELECT a.text FROM knowledge_aliases a WHERE a.entry_id=k.id "
        "ORDER BY a.id LIMIT 1)"
    )
    op.alter_column("knowledge_items", "title", nullable=False)
    op.create_foreign_key(
        "fk_knowledge_items_category",
        "knowledge_items",
        "knowledge_categories",
        ["category_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_knowledge_items_category_id", "knowledge_items", ["category_id"])
    op.drop_column("knowledge_items", "summary")
    op.drop_column("knowledge_items", "content_format")
    op.add_column("ingest_jobs", sa.Column("category_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_ingest_jobs_category",
        "ingest_jobs",
        "knowledge_categories",
        ["category_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.drop_column("ingest_jobs", "input_aliases")
    op.drop_table("knowledge_aliases")
