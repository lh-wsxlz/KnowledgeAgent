from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class KnowledgeTypeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    description: str | None = Field(default=None, max_length=500)


class KnowledgeTypeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None
    created_by_ai: bool
    created_at: datetime


class KnowledgeTypeUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=50)
    description: str | None = Field(default=None, max_length=500)


class TypeMergeInput(BaseModel):
    source_id: int
    target_id: int


class TypeDeleteImpactOut(BaseModel):
    type_id: int
    name: str
    knowledge_count: int
    sample_titles: list[str]


class TypeDeleteInput(BaseModel):
    knowledge_action: Literal["unclassify", "move"] = "unclassify"
    target_type_id: int | None = None


class TypeSuggestionOut(BaseModel):
    action: Literal["merge", "rename"]
    source_id: int
    target_id: int | None = None
    new_name: str | None = None
    reason: str


class TypeSuggestionResponse(BaseModel):
    suggestions: list[TypeSuggestionOut] = Field(default_factory=list)


class TextIngestInput(BaseModel):
    content: str = Field(min_length=1)
    title: str | None = Field(default=None, max_length=255)
    tags: list[str] = Field(default_factory=list)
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
    title: str | None = Field(default=None, max_length=255)
    content: str | None = Field(default=None, min_length=1)
    tags: list[str] | None = None
    type_id: int | None = None
    content_format: str | None = Field(default=None, max_length=20)
    summary: str | None = None


class KnowledgeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_job_id: int | None
    type_id: int | None
    type_name: str | None
    suggested_type_name: str | None
    type_confidence: float | None
    type_reason: str | None
    title: str | None
    query_links: list["KnowledgeQueryLinkOut"]
    tags: list[str]
    content: str
    content_format: str
    summary: str | None
    status: str
    ai_notes: list[dict] | None
    created_at: datetime
    updated_at: datetime


class KnowledgeQueryLinkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    question_text: str
    source_type: str
    confidence: float
    created_at: datetime
    last_seen_at: datetime


class KnowledgeListOut(BaseModel):
    items: list[KnowledgeOut]
    total: int
    offset: int
    limit: int


class DashboardOut(BaseModel):
    total_knowledge: int
    question_count: int
    pending_agent_actions: int
    pending_review: int
    active_jobs: int
    recent_knowledge: list[KnowledgeOut]
    pending_batches: list[IngestJobOut]
    active_batch_list: list[IngestJobOut]


class JobDetailOut(BaseModel):
    job: IngestJobOut
    drafts: list[KnowledgeOut]
    events: list[IngestJobEventOut]


class RevisionRequest(BaseModel):
    instruction: str = Field(min_length=1)
    knowledge_ids: list[int] | None = None


class ReviewDraftIdsInput(BaseModel):
    knowledge_ids: list[int] = Field(min_length=1, max_length=200)


class ReviewDraftTypeInput(ReviewDraftIdsInput):
    type_id: int | None = None


class KnowledgeBatchInput(BaseModel):
    knowledge_ids: list[int] = Field(min_length=1, max_length=200)
    action: Literal["set_type", "delete"]
    type_id: int | None = None


class BatchResultOut(BaseModel):
    updated: int


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    title: str
    message: str
    related_id: int | None
    is_read: bool
    created_at: datetime
