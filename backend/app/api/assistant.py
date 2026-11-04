import hashlib
import json
import math
import random
import re
from collections.abc import AsyncIterator
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.database import async_session, get_db
from app.models.assistant import (
    ChatMessage,
    ChatSession,
    QuizAttempt,
    QuizQuestion,
    WrongQuestion,
)
from app.models.knowledge import KnowledgeItem
from app.models.users import User, utc_now
from app.schemas.assistant import (
    ChatMessageOut,
    ChatRequest,
    ChatSessionCreate,
    ChatSessionDetailOut,
    ChatSessionOut,
    ExplanationOut,
    QuizAnswerInput,
    QuizAnswerOut,
    QuizQuestionOut,
    WrongQuestionOut,
    WrongQuestionUpdate,
)
from app.services.ai_client import chat_json, chat_text, embed_texts, stream_chat


router = APIRouter(prefix="/assistant", tags=["assistant"])


async def _owned_session(
    db: AsyncSession,
    session_id: int,
    user_id: int,
) -> ChatSession:
    session = await db.get(ChatSession, session_id)
    if not session or session.user_id != user_id:
        raise HTTPException(status_code=404, detail="会话不存在")
    return session


def _cosine(left: list[float], right: list[float]) -> float:
    numerator = sum(a * b for a, b in zip(left, right, strict=False))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if not left_norm or not right_norm:
        return 0.0
    return numerator / (left_norm * right_norm)


async def _retrieve_knowledge(
    user_id: int,
    query: str,
    limit: int = 4,
) -> list[KnowledgeItem]:
    async with async_session() as db:
        items = list(
            (
                await db.scalars(
                    select(KnowledgeItem)
                    .where(
                        KnowledgeItem.user_id == user_id,
                        KnowledgeItem.status == "approved",
                        KnowledgeItem.deleted_at.is_(None),
                    )
                    .limit(300)
                )
            ).all()
        )
    if not items:
        return []

    try:
        query_vector = (await embed_texts([query]))[0]
        ranked = sorted(
            (
                (_cosine(query_vector, item.embedding or []), item)
                for item in items
                if item.embedding
            ),
            key=lambda pair: pair[0],
            reverse=True,
        )
        if ranked:
            return [item for _, item in ranked[:limit]]
    except Exception:
        pass

    terms = set(query.lower())
    return sorted(
        items,
        key=lambda item: len(
            terms & set(f"{item.title}\n{item.content}".lower())
        ),
        reverse=True,
    )[:limit]


def _knowledge_context(items: list[KnowledgeItem]) -> str:
    if not items:
        return "用户知识库中没有检索到相关内容。"
    return "\n\n".join(
        f"[知识#{item.id}] {item.title}\n{item.content}" for item in items
    )


async def _chat_messages(
    session: ChatSession,
    user_content: str,
) -> tuple[list[dict[str, str]], list[dict]]:
    async with async_session() as db:
        messages = list(
            (
                await db.scalars(
                    select(ChatMessage)
                    .where(ChatMessage.session_id == session.id)
                    .order_by(ChatMessage.id)
                )
            ).all()
        )

    compact_candidates = [
        message
        for message in messages[:-10]
        if message.id > session.compacted_until_id
    ]
    if len(compact_candidates) >= 6:
        transcript = "\n".join(
            f"{message.role}: {message.content[:2000]}"
            for message in compact_candidates
        )
        summary = await chat_text(
            [
                {
                    "role": "system",
                    "content": (
                        "把已有摘要和新对话压缩成一份较短摘要，"
                        "保留事实、结论、用户偏好和未解决的问题。"
                    ),
                },
                {
                    "role": "user",
                    "content": f"已有摘要：\n{session.summary or '无'}\n\n新对话：\n{transcript}",
                },
            ],
            temperature=0.1,
        )
        async with async_session() as db:
            current = await db.get(ChatSession, session.id)
            if current:
                current.summary = summary
                current.compacted_until_id = compact_candidates[-1].id
                await db.commit()
        session.summary = summary
        session.compacted_until_id = compact_candidates[-1].id
        messages = messages[-10:]

    items = await _retrieve_knowledge(session.user_id, user_content)
    citations = [
        {"id": item.id, "title": item.title, "kind": "knowledge"}
        for item in items
    ]
    system = (
        "你是用户个人知识库的助手。优先基于提供的用户知识回答，并使用 "
        "[知识#编号] 标注依据。知识不足时可以补充通用知识，但必须明确写出"
        "‘模型补充（非知识库）’。不要虚构知识库内容。"
    )
    if session.summary:
        system += f"\n此前对话摘要：\n{session.summary}"
    system += f"\n用户知识：\n{_knowledge_context(items)}"

    history = [
        {"role": message.role, "content": message.content}
        for message in messages[-12:]
        if message.role in {"user", "assistant"}
    ]
    return [{"role": "system", "content": system}, *history], citations


@router.post(
    "/sessions",
    response_model=ChatSessionOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_session(
    payload: ChatSessionCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ChatSession:
    session = ChatSession(
        user_id=user.id,
        mode=payload.mode,
        title=payload.title or ("知识问答" if payload.mode == "retrieval" else "随堂提问"),
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return session


@router.get("/sessions", response_model=list[ChatSessionOut])
async def list_sessions(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ChatSession]:
    return list(
        (
            await db.scalars(
                select(ChatSession)
                .where(ChatSession.user_id == user.id)
                .order_by(ChatSession.updated_at.desc())
            )
        ).all()
    )


@router.get("/sessions/{session_id}", response_model=ChatSessionDetailOut)
async def get_session(
    session_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ChatSessionDetailOut:
    session = await _owned_session(db, session_id, user.id)
    messages = list(
        (
            await db.scalars(
                select(ChatMessage)
                .where(ChatMessage.session_id == session.id)
                .order_by(ChatMessage.id)
            )
        ).all()
    )
    return ChatSessionDetailOut(
        session=ChatSessionOut.model_validate(session),
        messages=[ChatMessageOut.model_validate(message) for message in messages],
    )


@router.post("/sessions/{session_id}/messages/stream")
async def stream_message(
    session_id: int,
    payload: ChatRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    session = await _owned_session(db, session_id, user.id)
    if session.mode != "retrieval":
        raise HTTPException(status_code=409, detail="当前会话不是检索模式")

    db.add(
        ChatMessage(
            session_id=session.id,
            role="user",
            content=payload.content,
        )
    )
    session.updated_at = utc_now()
    await db.commit()

    async def generate() -> AsyncIterator[str]:
        answer = ""
        citations: list[dict] = []
        try:
            messages, citations = await _chat_messages(session, payload.content)
            yield f"event: meta\ndata: {json.dumps({'citations': citations}, ensure_ascii=False)}\n\n"
            async for token in stream_chat(messages):
                answer += token
                yield f"event: token\ndata: {json.dumps({'text': token}, ensure_ascii=False)}\n\n"
            async with async_session() as stream_db:
                stream_db.add(
                    ChatMessage(
                        session_id=session.id,
                        role="assistant",
                        content=answer,
                        citations=citations,
                    )
                )
                current = await stream_db.get(ChatSession, session.id)
                if current:
                    current.updated_at = utc_now()
                await stream_db.commit()
            yield f"event: done\ndata: {json.dumps({'citations': citations}, ensure_ascii=False)}\n\n"
        except Exception as exc:
            message = str(exc)[:500]
            yield f"event: error\ndata: {json.dumps({'message': message}, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _normalize_answer(value: str) -> str:
    return re.sub(r"\s+", "", value).strip().lower()


async def _generate_question(user_id: int, session_id: int) -> QuizQuestion:
    async with async_session() as db:
        recycled = await db.scalar(
            select(QuizQuestion)
            .where(QuizQuestion.user_id == user_id)
            .order_by(QuizQuestion.last_used_at.asc(), func.rand())
            .limit(1)
        )
        if recycled:
            recycled.times_used += 1
            recycled.last_used_at = utc_now()
            await db.commit()
            await db.refresh(recycled)
            return recycled

        sources = list(
            (
                await db.scalars(
                    select(KnowledgeItem)
                    .where(
                        KnowledgeItem.user_id == user_id,
                        KnowledgeItem.status == "approved",
                        KnowledgeItem.deleted_at.is_(None),
                    )
                    .order_by(func.rand())
                    .limit(2)
                )
            ).all()
        )
    if not sources:
        raise HTTPException(status_code=409, detail="知识库为空，无法生成题目")

    question_type = random.choice(["mcq", "fill_blank", "short_answer"])
    generated = await chat_json(
        system=(
            "你是出题助手。根据给定知识生成一道题，只返回 JSON："
            '{"question":"题目","options":["A. ...","B. ..."],"answer":"答案",'
            '"hint":"提示","explanation":"详解","difficulty":"easy/medium/hard"}。'
            "选择题必须有 4 个选项且答案写成选项字母；填空题 answer 为填入内容；"
            "简答题 options 为 null。"
        ),
        user=(
            f"题型：{question_type}\n"
            + "\n\n".join(f"{item.title}\n{item.content}" for item in sources)
        ),
    )
    question = str(generated.get("question") or "").strip()
    answer = str(generated.get("answer") or "").strip()
    hint = str(generated.get("hint") or "先回忆知识关键词").strip()
    if not question or not answer:
        raise RuntimeError("模型没有生成有效题目")
    options = generated.get("options")
    if question_type != "mcq" or not isinstance(options, list) or len(options) < 2:
        options = None
    else:
        letters = "ABCD"
        normalized_options = []
        for index, option in enumerate(options[:4]):
            value = str(option).strip()
            if not re.match(r"^[A-DＡ-Ｄ][.、:：)]", value):
                value = f"{letters[index]}. {value}"
            normalized_options.append(value)
            if _normalize_answer(answer) in {
                _normalize_answer(value),
                _normalize_answer(value[3:]),
            }:
                answer = letters[index]
        options = normalized_options

    async with async_session() as db:
        item = QuizQuestion(
            user_id=user_id,
            session_id=session_id,
            knowledge_ids=[source.id for source in sources],
            question_type=question_type,
            question=question,
            options=options,
            answer=answer,
            hint=hint,
            explanation=str(generated.get("explanation") or "").strip() or None,
            difficulty=str(generated.get("difficulty") or "medium"),
            question_hash=hashlib.sha256(question.encode("utf-8")).hexdigest(),
            times_used=1,
            last_used_at=utc_now(),
        )
        db.add(item)
        await db.flush()
        await db.commit()
        await db.refresh(item)
    return item


@router.post("/sessions/{session_id}/quiz/next", response_model=QuizQuestionOut)
async def next_quiz_question(
    session_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> QuizQuestionOut:
    session = await _owned_session(db, session_id, user.id)
    if session.mode != "quiz":
        raise HTTPException(status_code=409, detail="当前会话不是提问模式")
    question = await _generate_question(user.id, session.id)
    db.add(
        ChatMessage(
            session_id=session.id,
            role="assistant",
            content=question.question,
            extra={
                "kind": "quiz",
                "question_id": question.id,
                "question_type": question.question_type,
                "options": question.options,
            },
        )
    )
    session.updated_at = utc_now()
    await db.commit()
    return QuizQuestionOut(
        id=question.id,
        question_type=question.question_type,
        question=question.question,
        options=question.options,
        hint=question.hint,
        difficulty=question.difficulty,
    )


@router.post("/questions/{question_id}/answer", response_model=QuizAnswerOut)
async def answer_question(
    question_id: int,
    payload: QuizAnswerInput,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> QuizAnswerOut:
    question = await db.get(QuizQuestion, question_id)
    if not question or question.user_id != user.id:
        raise HTTPException(status_code=404, detail="题目不存在")

    if question.question_type in {"mcq", "fill_blank"}:
        user_answer = payload.answer
        if question.question_type == "mcq" and len(question.answer) == 1:
            user_answer = user_answer.strip()[:1]
        is_correct = _normalize_answer(user_answer) == _normalize_answer(question.answer)
        score = 100 if is_correct else 0
        feedback = "回答正确。" if is_correct else "答案不正确，可以查看详解后重试。"
    else:
        result = await chat_json(
            system=(
                "评分简答题。只返回 JSON："
                '{"score":0到100整数,"is_correct":布尔值,"feedback":"简短反馈"}'
            ),
            user=(
                f"题目：{question.question}\n标准答案：{question.answer}\n"
                f"用户答案：{payload.answer}"
            ),
        )
        score = max(0, min(100, int(result.get("score", 0))))
        is_correct = bool(result.get("is_correct", score >= 70))
        feedback = str(result.get("feedback") or "已完成评分")

    attempt = QuizAttempt(
        user_id=user.id,
        question_id=question.id,
        user_answer=payload.answer,
        is_correct=is_correct,
        score=score,
        feedback=feedback,
    )
    db.add(attempt)
    await db.flush()

    session = await _owned_session(db, question.session_id, user.id)
    db.add(
        ChatMessage(
            session_id=session.id,
            role="user",
            content=payload.answer,
            extra={"kind": "quiz_answer", "question_id": question.id},
        )
    )
    db.add(
        ChatMessage(
            session_id=session.id,
            role="assistant",
            content=f"得分：{score}。{feedback}",
            extra={
                "kind": "quiz_result",
                "question_id": question.id,
                "is_correct": is_correct,
                "score": score,
            },
        )
    )
    session.updated_at = utc_now()

    if not is_correct:
        wrong = await db.scalar(
            select(WrongQuestion).where(
                WrongQuestion.user_id == user.id,
                WrongQuestion.question_id == question.id,
                WrongQuestion.deleted_at.is_(None),
            )
        )
        if wrong:
            wrong.user_answer = payload.answer
            wrong.feedback = feedback
            wrong.updated_at = utc_now()
        else:
            db.add(
                WrongQuestion(
                    user_id=user.id,
                    question_id=question.id,
                    user_answer=payload.answer,
                    feedback=feedback,
                    difficulty=question.difficulty,
                )
            )

    await db.commit()
    return QuizAnswerOut(
        attempt_id=attempt.id,
        is_correct=is_correct,
        score=score,
        feedback=feedback,
        correct_answer=question.answer,
    )


@router.post("/questions/{question_id}/explanation", response_model=ExplanationOut)
async def question_explanation(
    question_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ExplanationOut:
    question = await db.get(QuizQuestion, question_id)
    if not question or question.user_id != user.id:
        raise HTTPException(status_code=404, detail="题目不存在")
    if not question.explanation:
        question.explanation = await chat_text(
            [
                {
                    "role": "system",
                    "content": "请给出简洁、准确、有步骤的题目详解。",
                },
                {
                    "role": "user",
                    "content": (
                        f"题目：{question.question}\n答案：{question.answer}\n"
                        f"提示：{question.hint}"
                    ),
                },
            ]
        )
        session = await db.get(ChatSession, question.session_id)
        db.add(
            ChatMessage(
                session_id=question.session_id,
                role="assistant",
                content=f"题目详解：{question.explanation}",
                extra={"kind": "quiz_explanation", "question_id": question.id},
            )
        )
        if session:
            session.updated_at = utc_now()
        await db.commit()
    return ExplanationOut(explanation=question.explanation)


async def _wrong_question_out(db: AsyncSession, wrong: WrongQuestion) -> WrongQuestionOut:
    question = await db.get(QuizQuestion, wrong.question_id)
    if not question:
        raise HTTPException(status_code=404, detail="题目不存在")
    return WrongQuestionOut(
        id=wrong.id,
        question_id=wrong.question_id,
        user_answer=wrong.user_answer,
        feedback=wrong.feedback,
        note=wrong.note,
        tags=wrong.tags or [],
        difficulty=wrong.difficulty,
        question=question.question,
        question_type=question.question_type,
        options=question.options,
        answer=question.answer,
        explanation=question.explanation,
        created_at=wrong.created_at,
        updated_at=wrong.updated_at,
    )


@router.get("/wrong-questions", response_model=list[WrongQuestionOut])
async def list_wrong_questions(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[WrongQuestionOut]:
    wrong_items = list(
        (
            await db.scalars(
                select(WrongQuestion)
                .where(
                    WrongQuestion.user_id == user.id,
                    WrongQuestion.deleted_at.is_(None),
                )
                .order_by(WrongQuestion.updated_at.desc())
            )
        ).all()
    )
    return [await _wrong_question_out(db, item) for item in wrong_items]


@router.patch("/wrong-questions/{wrong_id}", response_model=WrongQuestionOut)
async def update_wrong_question(
    wrong_id: int,
    payload: WrongQuestionUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WrongQuestionOut:
    wrong = await db.get(WrongQuestion, wrong_id)
    if not wrong or wrong.user_id != user.id or wrong.deleted_at is not None:
        raise HTTPException(status_code=404, detail="错题不存在")
    for field, value in payload.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(wrong, field, value)
    await db.commit()
    await db.refresh(wrong)
    return await _wrong_question_out(db, wrong)


@router.delete("/wrong-questions/{wrong_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_wrong_question(
    wrong_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    wrong = await db.get(WrongQuestion, wrong_id)
    if not wrong or wrong.user_id != user.id or wrong.deleted_at is not None:
        raise HTTPException(status_code=404, detail="错题不存在")
    wrong.deleted_at = utc_now()
    await db.commit()
