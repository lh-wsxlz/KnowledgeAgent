from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=50)


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    created_at: datetime


class KnowledgeTypeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=50)


class KnowledgeTypeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    created_by_ai: bool
    created_at: datetime


class TextIngestInput(BaseModel):
    content: str = Field(min_length=1)
    title: str | None = Field(default=None, max_length=255)
    category_id: int | None = None
    instruction: str | None = None


class IngestJobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    original_name: str | None
    status: str
    stage: str
    progress: int
    error: str | None
    draft_count: int
    created_at: datetime
    completed_at: datetime | None


class IngestJobEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    event: str
    message: str
    data: dict
    created_at: datetime


class KnowledgeUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    content: str | None = Field(default=None, min_length=1)
    category_id: int | None = None
    type_id: int | None = None


class KnowledgeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_job_id: int | None
    category_id: int | None
    type_id: int | None
    title: str
    content: str
    status: str
    ai_notes: list[dict] | None
    created_at: datetime
    updated_at: datetime


class KnowledgeListOut(BaseModel):
    items: list[KnowledgeOut]
    total: int
    offset: int
    limit: int


class JobDetailOut(BaseModel):
    job: IngestJobOut
    drafts: list[KnowledgeOut]
    events: list[IngestJobEventOut]


class RevisionRequest(BaseModel):
    instruction: str = Field(min_length=1)
    knowledge_ids: list[int] | None = None


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    title: str
    message: str
    related_id: int | None
    is_read: bool
    created_at: datetime
