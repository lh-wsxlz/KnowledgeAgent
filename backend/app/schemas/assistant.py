from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ChatSessionCreate(BaseModel):
    mode: Literal["retrieval", "quiz", "agent"]
    title: str | None = Field(default=None, max_length=100)


class ChatSessionUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=100)


class ChatSessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    mode: str
    title: str
    summary: str | None
    created_at: datetime
    updated_at: datetime


class ChatMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    content: str
    citations: list[dict] | None
    extra: dict | None
    created_at: datetime


class ChatSessionDetailOut(BaseModel):
    session: ChatSessionOut
    messages: list[ChatMessageOut]


class ChatRequest(BaseModel):
    content: str = Field(min_length=1)


class AgentActionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    session_id: int | None
    action_type: str
    payload: dict
    summary: str
    status: str
    result: dict | None
    error: str | None
    created_at: datetime
    executed_at: datetime | None


class QuizQuestionOut(BaseModel):
    id: int
    question_type: str
    question: str
    options: list[str] | None
    hint: str
    difficulty: str


class QuizAnswerInput(BaseModel):
    answer: str = Field(min_length=1)


class QuizAnswerOut(BaseModel):
    attempt_id: int
    is_correct: bool
    score: int
    feedback: str
    correct_answer: str


class ExplanationOut(BaseModel):
    explanation: str


class WrongQuestionUpdate(BaseModel):
    note: str | None = None
    tags: list[str] | None = None
    difficulty: str | None = None


class WrongQuestionOut(BaseModel):
    id: int
    question_id: int
    user_answer: str
    feedback: str
    note: str
    tags: list[str]
    difficulty: str
    question: str
    question_type: str
    options: list[str] | None
    answer: str
    explanation: str | None
    created_at: datetime
    updated_at: datetime
