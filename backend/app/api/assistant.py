import asyncio
import hashlib
import json
import logging
import random
import re
from collections.abc import AsyncIterator
from typing import Any, TypedDict

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from langgraph.graph import END, START, StateGraph
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.config import settings
from app.database import async_session, get_db
from app.models.assistant import (
    AgentAction,
    ChatMessage,
    ChatSession,
    QuizAttempt,
    QuizQuestion,
    WrongQuestion,
)
from app.models.knowledge import (
    IngestJob,
    KnowledgeItem,
    KnowledgeQueryLink,
    KnowledgeType,
)
from app.models.users import User, utc_now
from app.schemas.assistant import (
    AgentActionOut,
    ChatMessageOut,
    ChatRequest,
    ChatSessionCreate,
    ChatSessionDetailOut,
    ChatSessionOut,
    ChatSessionUpdate,
    ExplanationOut,
    QuizAnswerInput,
    QuizAnswerOut,
    QuizQuestionOut,
    WrongQuestionOut,
    WrongQuestionUpdate,
)
from app.services.ai_client import chat_json, chat_text, embed_texts, stream_chat
from app.services.retrieval import (
    cosine_similarity,
    load_entry_search_text_map,
)


router = APIRouter(prefix="/assistant", tags=["assistant"])
logger = logging.getLogger(__name__)


async def _owned_session(
    db: AsyncSession,
    session_id: int,
    user_id: int,
) -> ChatSession:
    session = await db.get(ChatSession, session_id)
    if not session or session.user_id != user_id or session.deleted_at is not None:
        raise HTTPException(status_code=404, detail="会话不存在")
    return session


async def _record_query_links(
    db: AsyncSession,
    user_id: int,
    session_id: int,
    message_id: int,
    question: str,
    citations: list[dict],
) -> None:
    normalized = re.sub(r"\s+", "", question.strip().lower())[:500]
    for citation in citations:
        entry_id = int(citation["id"])
        link = await db.scalar(
            select(KnowledgeQueryLink).where(
                KnowledgeQueryLink.user_id == user_id,
                KnowledgeQueryLink.entry_id == entry_id,
                KnowledgeQueryLink.normalized_question == normalized,
            )
        )
        if link:
            link.chat_session_id = session_id
            link.chat_message_id = message_id
            link.last_seen_at = utc_now()
        else:
            db.add(
                KnowledgeQueryLink(
                    user_id=user_id,
                    entry_id=entry_id,
                    question_text=question.strip()[:500],
                    normalized_question=normalized,
                    confidence=float(citation.get("confidence") or 0.8),
                    source_type=str(citation.get("kind") or "chat_citation"),
                    chat_session_id=session_id,
                    chat_message_id=message_id,
                )
            )


def _agent_action_out(action: AgentAction) -> dict:
    return {
        "id": action.id,
        "session_id": action.session_id,
        "action_type": action.action_type,
        "payload": action.payload,
        "summary": action.summary,
        "status": action.status,
        "result": action.result,
        "error": action.error,
        "created_at": action.created_at.isoformat(),
        "executed_at": action.executed_at.isoformat() if action.executed_at else None,
    }


def _message_out(
    message: ChatMessage,
    actions: dict[int, AgentAction],
) -> ChatMessageOut:
    extra = dict(message.extra or {})
    action_data = extra.get("action")
    if isinstance(action_data, dict):
        action = actions.get(int(action_data.get("id") or 0))
        if action:
            extra["action"] = _agent_action_out(action)
    return ChatMessageOut(
        id=message.id,
        role=message.role,
        content=message.content,
        citations=message.citations,
        extra=extra or None,
        created_at=message.created_at,
    )


READ_ONLY_TOOLS = {
    "search_knowledge",
    "find_similar_knowledge",
    "list_types",
    "get_knowledge",
    "get_dashboard",
    "list_pending_reviews",
    "get_ingest_job",
    "list_wrong_questions",
    "get_quiz_hint",
}

WRITE_TOOLS = {
    "create_knowledge",
    "update_knowledge_draft",
    "revise_review",
    "generate_quiz_question",
    "submit_quiz_answer",
    "explain_quiz_answer",
}

DANGEROUS_TOOLS = {
    "approve_review",
    "reject_review",
    "update_knowledge",
    "delete_knowledge",
    "delete_type",
    "merge_types",
    "rename_type",
    "delete_wrong_question",
}

TOOL_LABELS = {
    "search_knowledge": "搜索知识",
    "find_similar_knowledge": "查找相关知识",
    "list_types": "读取知识类型",
    "get_knowledge": "读取知识详情",
    "get_dashboard": "读取工作台",
    "list_pending_reviews": "读取待审核批次",
    "get_ingest_job": "读取入库任务",
    "list_wrong_questions": "读取错题本",
    "generate_quiz_question": "生成练习题",
    "submit_quiz_answer": "提交答案并评分",
    "get_quiz_hint": "查看题目提示",
    "explain_quiz_answer": "生成题目详解",
    "create_knowledge": "创建知识录入任务",
    "update_knowledge_draft": "修改知识草稿",
    "revise_review": "发起 AI 修改",
    "approve_review": "批准审核批次",
    "reject_review": "拒绝审核批次",
    "update_knowledge": "修改正式知识",
    "delete_knowledge": "删除知识",
    "delete_type": "删除类型",
    "merge_types": "合并类型",
    "rename_type": "重命名类型",
    "delete_wrong_question": "删除错题",
}

MAX_AGENT_STEPS = 5
_INGEST_WORDS = ("整理", "录入", "入库", "保存到知识库", "加入知识库", "提取知识")
_INSTRUCTION_WITH_COLON = re.compile(
    r"^(?P<instruction>.{0,140}?(?:整理|录入|入库|保存|加入知识库|提取知识)"
    r".{0,40}?)[:：]\s*(?P<source>[\s\S]+)$"
)


def _prepare_agent_input(content: str) -> tuple[str, str | None]:
    if len(content) <= settings.AGENT_INLINE_SOURCE_CHARS:
        return content, None
    if not any(word in content for word in _INGEST_WORDS):
        return content, None

    match = _INSTRUCTION_WITH_COLON.match(content)
    if match and len(match.group("source").strip()) >= settings.AGENT_INLINE_SOURCE_CHARS:
        return match.group("instruction").strip(), match.group("source").strip()

    first_line, separator, rest = content.partition("\n")
    if (
        separator
        and len(first_line) <= 160
        and any(word in first_line for word in _INGEST_WORDS)
        and len(rest.strip()) >= settings.AGENT_INLINE_SOURCE_CHARS
    ):
        return first_line.strip(), rest.strip()

    return "请整理并录入以下知识，保留原有结构和问答关系。", content.strip()


def _tool_label(tool: str) -> str:
    return TOOL_LABELS.get(tool, tool or "工具")


async def _emit_agent_status(
    state: "AgentLoopState",
    stage: str,
    message: str,
    *,
    tool: str | None = None,
) -> None:
    callback = state.get("status_callback")
    if callback is None:
        return
    await callback(
        {
            "stage": stage,
            "message": message,
            "tool": tool,
            "step": state.get("steps", 0),
        }
    )


AGENT_TOOL_PROMPT = """
AGENT_PLANNER_V2。你是个人知识库的操作助手。
只返回 JSON：
{"tool":"工具名","args":{},"reply":"给用户的简短说明","done":true}

只读工具：
- search_knowledge: args.query
- find_similar_knowledge: args.query，仅当用户明确要求相似或关联知识
- list_types: 查看全部扁平类型
- get_knowledge: args.entry_id
- get_dashboard: 查看工作台统计
- list_pending_reviews: 查看待审核批次
- get_ingest_job: args.job_id
- list_wrong_questions: 查看错题
- generate_quiz_question: args.question_type?，生成一道练习题
- submit_quiz_answer: args.question_id, args.answer，提交当前题目的答案
- get_quiz_hint: args.question_id，查看题目提示
- explain_quiz_answer: args.question_id，生成题目详解

写入工具：
- create_knowledge：短内容传 args.content；长内容使用 args.source_message_id，
  不要重新生成或复制长原文。可同时传 title?/tags?/instruction?。
- update_knowledge_draft: args.entry_id，以及 title/content/summary/type_id/tags 中要修改的字段
- revise_review: args.job_id, args.instruction, args.knowledge_ids?

高风险工具，系统会先生成确认卡片：
- approve_review: args.job_id
- reject_review: args.job_id
- update_knowledge: args.entry_id，以及要修改的字段
- delete_knowledge: args.entry_id
- delete_type: args.type_id, args.knowledge_action(unclassify|move), args.target_type_id?
- merge_types: args.source_id, args.target_id
- rename_type: args.type_id, args.new_name
- delete_wrong_question: args.wrong_id

done=true 表示本轮任务已经完成；只有确实需要继续查看工具结果后再调用工具时才设 done=false。
不要虚构 ID。调用高风险工具时，由系统生成确认卡片，用户确认前不能执行。
"""


async def _execute_agent_tool(
    db: AsyncSession,
    user: User,
    session: ChatSession,
    tool: str,
    args: dict,
) -> tuple[str, dict]:
    if tool not in READ_ONLY_TOOLS | WRITE_TOOLS | DANGEROUS_TOOLS:
        return "这个操作暂不支持。", {"result_type": "error"}

    if tool in {"search_knowledge", "find_similar_knowledge"}:
        query = str(args.get("query") or "").strip()
        if not query:
            return "请提供要搜索的问题。", {}
        limit = 8 if tool == "find_similar_knowledge" else 4
        retrieval_meta: dict = {}
        items = await _retrieve_knowledge(
            user.id,
            query,
            limit=limit,
            result_meta=retrieval_meta,
        )
        citations = [
            {
                "id": item.id,
                "title": item.title or f"知识 {item.id}",
                "kind": "similar" if tool == "find_similar_knowledge" and index >= 4 else "knowledge",
                "confidence": 0.8,
                "retrieval_mode": retrieval_meta["mode"],
            }
            for index, item in enumerate(items)
        ]
        return f"已检索到 {len(items)} 条知识。", {
            "result_type": "knowledge_context",
            "query": query,
            "context": await _knowledge_context(items),
            "citations": citations,
            "retrieval": retrieval_meta,
            "wants_similar": tool == "find_similar_knowledge",
        }

    if tool == "create_knowledge":
        source_message_id = args.get("source_message_id")
        source_message = None
        if source_message_id is not None:
            try:
                source_message = await db.get(ChatMessage, int(source_message_id))
            except (TypeError, ValueError):
                source_message = None
            if (
                not source_message
                or source_message.session_id != session.id
                or source_message.role != "user"
                or not source_message.source_text
            ):
                return "知识源不存在或无权访问。", {"result_type": "error"}
            content = source_message.source_text
        else:
            content = str(args.get("content") or "").strip()
        if not content:
            return "请提供要录入的知识内容。", {}
        from app.services.knowledge_pipeline import run_ingest_job, start_background

        tags = args.get("tags") if isinstance(args.get("tags"), list) else []
        job = IngestJob(
            user_id=user.id,
            kind="text",
            input_text=content,
            title_hint=str(args.get("title") or "").strip() or None,
            input_tags=[str(tag)[:50] for tag in tags],
            instruction=(
                str(args.get("instruction") or "").strip()
                or (source_message.content if source_message else "")
                or None
            ),
        )
        db.add(job)
        await db.commit()
        await db.refresh(job)
        start_background(run_ingest_job(job.id, user.id))
        return (
            f"已启动知识审核任务 #{job.id}，完成后会通知你整批审核。",
            {"result_type": "job_started", "job_id": job.id},
        )

    if tool == "list_types":
        kinds = list(
            (
                await db.scalars(
                    select(KnowledgeType)
                    .where(KnowledgeType.user_id == user.id)
                    .order_by(KnowledgeType.name)
                )
            ).all()
        )
        return (
            "当前类型：" + "；".join(kind.name for kind in kinds)
            if kinds
            else "当前还没有类型。",
            {
                "result_type": "types",
                "types": [{"id": kind.id, "name": kind.name} for kind in kinds],
            },
        )

    if tool == "get_knowledge":
        item = await db.get(KnowledgeItem, int(args.get("entry_id") or 0))
        if not item or item.user_id != user.id or item.deleted_at is not None:
            return "知识条目不存在。", {"result_type": "error"}
        from app.api.knowledge import _knowledge_outputs

        knowledge = (await _knowledge_outputs(db, [item]))[0].model_dump(mode="json")
        return (
            f"已打开知识：{knowledge.get('title') or f'知识 {item.id}'}",
            {"result_type": "knowledge_detail", "knowledge": knowledge},
        )

    if tool == "get_dashboard":
        from app.api.knowledge import dashboard

        data = (await dashboard(user, db)).model_dump(mode="json")
        return (
            (
                f"知识 {data['total_knowledge']} 条，"
                f"待审核 {data['pending_review']} 批，"
                f"AI 任务 {data['active_jobs']} 个。"
            ),
            {"result_type": "dashboard", "dashboard": data},
        )

    if tool == "list_pending_reviews":
        jobs = list(
            (
                await db.scalars(
                    select(IngestJob)
                    .where(
                        IngestJob.user_id == user.id,
                        IngestJob.status == "pending_review",
                    )
                    .order_by(IngestJob.created_at.desc())
                )
            ).all()
        )
        return (
            f"当前有 {len(jobs)} 个待审核批次。",
            {
                "result_type": "reviews",
                "jobs": [
                    {
                        "id": job.id,
                        "draft_count": job.draft_count,
                        "stage": job.stage,
                    }
                    for job in jobs
                ],
            },
        )

    if tool == "get_ingest_job":
        from app.api.knowledge import get_job_detail

        detail = await get_job_detail(int(args.get("job_id") or 0), user, db)
        data = detail.model_dump(mode="json")
        return (
            f"任务 #{data['job']['id']}：{data['job']['status']}，"
            f"{data['job']['draft_count']} 个草稿。",
            {"result_type": "job_detail", "job": data["job"]},
        )

    if tool == "list_wrong_questions":
        wrong_items = list(
            (
                await db.scalars(
                    select(WrongQuestion)
                    .where(
                        WrongQuestion.user_id == user.id,
                        WrongQuestion.deleted_at.is_(None),
                    )
                    .order_by(WrongQuestion.updated_at.desc())
                    .limit(20)
                )
            ).all()
        )
        output = [await _wrong_question_out(db, item) for item in wrong_items]
        return (
            f"当前有 {len(output)} 道错题。",
            {
                "result_type": "wrong_questions",
                "wrong_questions": [
                    item.model_dump(mode="json") for item in output
                ],
            },
        )

    if tool == "update_knowledge_draft":
        from app.api.knowledge import update_knowledge
        from app.schemas.knowledge import KnowledgeUpdate

        item = await db.get(KnowledgeItem, int(args.get("entry_id") or 0))
        if (
            not item
            or item.user_id != user.id
            or item.deleted_at is not None
            or item.status != "pending_review"
        ):
            return "只能直接修改待审核草稿。", {"result_type": "error"}
        fields = {
            key: args[key]
            for key in ("title", "content", "summary", "type_id", "tags", "content_format")
            if key in args
        }
        knowledge = await update_knowledge(
            item.id,
            KnowledgeUpdate(**fields),
            user,
            db,
        )
        return (
            "知识草稿已更新。",
            {
                "result_type": "knowledge_detail",
                "knowledge": knowledge.model_dump(mode="json"),
            },
        )

    if tool == "revise_review":
        from app.api.knowledge import revise_drafts
        from app.schemas.knowledge import RevisionRequest

        job = await revise_drafts(
            int(args.get("job_id") or 0),
            RevisionRequest(
                instruction=str(args.get("instruction") or "").strip() or "润色并检查知识草稿",
                knowledge_ids=args.get("knowledge_ids") or None,
            ),
            user,
            db,
        )
        return (
            f"已启动批次 #{job.id} 的 AI 修订。",
            {"result_type": "job_started", "job_id": job.id},
        )

    if tool == "generate_quiz_question":
        requested_type = str(args.get("question_type") or "").strip()
        question = await _generate_question(
            user.id,
            session.id,
            requested_type
            if requested_type in {"mcq", "fill_blank", "short_answer"}
            else None,
        )
        return (
            "已生成一道练习题，请作答。",
            {
                "result_type": "quiz_question",
                "question_id": question.id,
                "question_type": question.question_type,
                "question": question.question,
                "options": question.options,
                "hint": question.hint,
                "difficulty": question.difficulty,
            },
        )

    if tool in {
        "submit_quiz_answer",
        "get_quiz_hint",
        "explain_quiz_answer",
    }:
        try:
            question_id = int(args.get("question_id"))
        except (TypeError, ValueError):
            return "请提供当前题目 ID。", {"result_type": "error"}
        question = await _owned_question(db, question_id, user.id)
        if question.session_id != session.id:
            return "题目不属于当前会话。", {"result_type": "error"}

        if tool == "get_quiz_hint":
            return question.hint, {
                "result_type": "quiz_hint",
                "question_id": question.id,
                "hint": question.hint,
            }
        if tool == "explain_quiz_answer":
            explanation = await _ensure_question_explanation(question)
            return explanation, {
                "result_type": "quiz_explanation",
                "question_id": question.id,
                "explanation": explanation,
            }

        answer = str(args.get("answer") or "").strip()
        if not answer:
            return "请提供答案。", {"result_type": "error"}
        result = await _score_quiz_answer(db, user, question, answer)
        await db.commit()
        return (
            f"得分：{result.score}。{result.feedback}",
            {
                "result_type": "quiz_answer",
                "question_id": question.id,
                "attempt_id": result.attempt_id,
                "is_correct": result.is_correct,
                "score": result.score,
                "correct_answer": result.correct_answer,
            },
        )

    if tool in DANGEROUS_TOOLS:
        label = _tool_label(tool)
        action = AgentAction(
            user_id=user.id,
            session_id=session.id,
            action_type=tool,
            payload=args,
            summary=f"{label}：{args}",
        )
        db.add(action)
        await db.flush()
        return (
            f"准备执行：{label}。请确认后继续。",
            {
                "result_type": "pending_action",
                "action": _agent_action_out(action),
            },
        )

    return "这个操作暂不支持。", {"result_type": "error"}


class AgentLoopState(TypedDict, total=False):
    content: str
    source_message_id: int | None
    source_characters: int
    observations: list[dict]
    steps: int
    tool: str
    args: dict
    reply: str
    done: bool
    last_reply: str
    last_extra: dict
    db: Any
    user: Any
    session: Any
    status_callback: Any


async def _agent_plan_node(state: AgentLoopState) -> AgentLoopState:
    steps = int(state.get("steps", 0)) + 1
    observations = state.get("observations", [])
    if steps > MAX_AGENT_STEPS:
        return {
            "steps": steps,
            "tool": "finish",
            "done": True,
            "reply": state.get("last_reply") or "已达到本轮工具调用上限。",
        }

    observation_text = json.dumps(observations[-4:], ensure_ascii=False, default=str)
    source_context = ""
    if state.get("source_message_id"):
        source_context = (
            f"\n附加知识源：source_message_id={state['source_message_id']}，"
            f"共 {state.get('source_characters', 0)} 字。原文不在当前上下文中，"
            "调用 create_knowledge 时必须传 source_message_id，不要复制原文。"
        )
    pending_question_context = ""
    db = state.get("db")
    user = state.get("user")
    session = state.get("session")
    if (
        isinstance(db, AsyncSession)
        and isinstance(getattr(user, "id", None), int)
        and isinstance(getattr(session, "id", None), int)
    ):
        pending = await _pending_quiz_question(
            db,
            session.id,
            user.id,
        )
        if pending:
            pending_question_context = (
                f"\n当前待回答题目：question_id={pending.id}，"
                f"题型={pending.question_type}，题目={pending.question[:300]}，"
                f"选项={json.dumps(pending.options, ensure_ascii=False)}。"
                "如果用户是在回答这道题，调用 submit_quiz_answer；"
                "如果用户要求提示或详解，调用对应工具。"
            )
    await _emit_agent_status(
        state,
        "planning",
        "正在分析请求并选择工具",
    )
    plan = await chat_json(
        system=AGENT_TOOL_PROMPT,
        user=(
            f"用户请求：{state['content']}{source_context}"
            f"{pending_question_context}\n"
            f"已完成工具调用：{observation_text[:8000] if observations else '无'}\n"
            f"当前步骤：{steps}/{MAX_AGENT_STEPS}"
        ),
        max_tokens=settings.AGENT_PLAN_MAX_TOKENS,
    )
    tool = str(plan.get("tool") or "finish")
    args = plan.get("args") if isinstance(plan.get("args"), dict) else {}
    await _emit_agent_status(
        state,
        "planned",
        "正在整理回答"
        if tool == "finish"
        else f"已选择工具：{_tool_label(tool)}",
        tool=tool,
    )
    return {
        "steps": steps,
        "tool": tool,
        "args": args,
        "reply": str(plan.get("reply") or "").strip() or "处理完成。",
        "done": bool(plan.get("done", True)),
    }


async def _agent_act_node(state: AgentLoopState) -> AgentLoopState:
    if state.get("tool") == "finish":
        return {
            "done": True,
            "last_reply": state.get("reply") or "处理完成。",
            "last_extra": {"result_type": "message"},
        }
    tool = state.get("tool", "")
    await _emit_agent_status(
        state,
        "acting",
        f"正在执行：{_tool_label(tool)}",
        tool=tool,
    )
    try:
        reply, extra = await _execute_agent_tool(
            state["db"],
            state["user"],
            state["session"],
            tool,
            state.get("args", {}),
        )
    except Exception as exc:
        reply = f"操作失败：{str(exc)[:300]}"
        extra = {"result_type": "error"}

    observation = {
        "tool": tool,
        "result_type": extra.get("result_type"),
        "reply": reply,
        "data": extra,
    }
    return {
        "observations": [*state.get("observations", []), observation],
        "last_reply": reply,
        "last_extra": extra,
        "done": bool(state.get("done", True))
        or extra.get("result_type")
        in {
            "knowledge_context",
            "pending_action",
            "job_started",
            "navigate",
            "quiz_question",
            "quiz_answer",
            "quiz_hint",
            "quiz_explanation",
        }
        or extra.get("result_type") == "error",
    }


def _agent_plan_route(state: AgentLoopState) -> str:
    return "end" if state.get("tool") == "finish" else "act"


def _agent_act_route(state: AgentLoopState) -> str:
    return "end" if state.get("done") else "plan"


_agent_builder = StateGraph(AgentLoopState)
_agent_builder.add_node("plan", _agent_plan_node)
_agent_builder.add_node("act", _agent_act_node)
_agent_builder.add_edge(START, "plan")
_agent_builder.add_conditional_edges(
    "plan",
    _agent_plan_route,
    {"act": "act", "end": END},
)
_agent_builder.add_conditional_edges(
    "act",
    _agent_act_route,
    {"plan": "plan", "end": END},
)
agent_graph = _agent_builder.compile()


async def _retrieve_knowledge(
    user_id: int,
    query: str,
    limit: int = 4,
    result_meta: dict | None = None,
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
        if result_meta is not None:
            result_meta.update(
                {
                    "mode": "no_knowledge",
                    "embedding_error": None,
                    "vector_count": 0,
                }
            )
        return []

    if result_meta is not None:
        result_meta["vector_count"] = sum(bool(item.embedding) for item in items)
    try:
        query_vector = (await embed_texts([query]))[0]
        ranked = sorted(
            (
                (cosine_similarity(query_vector, item.embedding or []), item)
                for item in items
                if item.embedding
            ),
            key=lambda pair: pair[0],
            reverse=True,
        )
        if ranked:
            if result_meta is not None:
                result_meta.update(
                    {
                        "mode": "embedding",
                        "embedding_error": None,
                    }
                )
            return [item for _, item in ranked[:limit]]
        if result_meta is not None:
            result_meta.update(
                {
                    "mode": "keyword_fallback",
                    "embedding_error": "知识库中没有可用向量",
                }
            )
    except Exception as exc:
        logger.warning("Embedding retrieval failed, using keyword fallback: %s", exc)
        if result_meta is not None:
            result_meta.update(
                {
                    "mode": "keyword_fallback",
                    "embedding_error": str(exc)[:500],
                }
            )

    text_map = await load_entry_search_text_map([item.id for item in items])
    terms = set(query.lower())
    return sorted(
        items,
        key=lambda item: len(
            terms
            & set(text_map.get(item.id, item.content).lower())
        ),
        reverse=True,
    )[:limit]


async def _knowledge_context(items: list[KnowledgeItem]) -> str:
    if not items:
        return "用户知识库中没有检索到相关内容。"
    text_map = await load_entry_search_text_map([item.id for item in items])
    return "\n\n".join(
        f"[知识#{item.id}] {text_map.get(item.id, item.content)}"
        for item in items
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

    wants_similar = any(
        keyword in user_content
        for keyword in ("相似知识", "相关知识点", "关联知识", "相近知识", "还有相关")
    )
    retrieval_meta: dict = {}
    items = await _retrieve_knowledge(
        session.user_id,
        user_content,
        limit=8 if wants_similar else 4,
        result_meta=retrieval_meta,
    )
    text_map = await load_entry_search_text_map([item.id for item in items])
    citations = [
        {
            "id": item.id,
            "title": item.title or f"知识 {item.id}",
            "kind": "similar" if wants_similar and index >= 4 else "knowledge",
            "confidence": 0.8,
            "retrieval_mode": retrieval_meta["mode"],
        }
        for index, item in enumerate(items)
    ]
    system = (
        "你是用户个人知识库的助手。优先基于提供的用户知识回答，并使用 "
        "[知识#编号] 标注依据。知识不足时可以补充通用知识，但必须明确写出"
        "‘模型补充（非知识库）’。不要虚构知识库内容。"
    )
    if session.summary:
        system += f"\n此前对话摘要：\n{session.summary}"
    system += f"\n用户知识：\n{await _knowledge_context(items)}"
    if wants_similar:
        system += (
            "\n用户明确要求附上相似或关联知识。请在回答后列出额外的相似知识点，"
            "并区分真正用于回答的知识与补充推荐。"
        )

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
    default_titles = {
        "retrieval": "知识问答",
        "quiz": "随堂提问",
        "agent": "AI 助手",
    }
    session = ChatSession(
        user_id=user.id,
        mode=payload.mode,
        title=payload.title or default_titles[payload.mode],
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
                .where(
                    ChatSession.user_id == user.id,
                    ChatSession.deleted_at.is_(None),
                )
                .order_by(ChatSession.updated_at.desc())
            )
        ).all()
    )


@router.patch("/sessions/{session_id}", response_model=ChatSessionOut)
async def update_session(
    session_id: int,
    payload: ChatSessionUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ChatSession:
    session = await _owned_session(db, session_id, user.id)
    session.title = payload.title.strip() or session.title
    session.updated_at = utc_now()
    await db.commit()
    await db.refresh(session)
    return session


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_session(
    session_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    session = await _owned_session(db, session_id, user.id)
    actions = list(
        (
            await db.scalars(
                select(AgentAction).where(
                    AgentAction.user_id == user.id,
                    AgentAction.session_id == session.id,
                    AgentAction.status == "pending_confirmation",
                )
            )
        ).all()
    )
    for action in actions:
        action.status = "cancelled"
        action.error = "会话已删除"
    session.deleted_at = utc_now()
    await db.commit()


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
    action_ids: set[int] = set()
    for message in messages:
        action_data = (message.extra or {}).get("action")
        if isinstance(action_data, dict):
            try:
                action_ids.add(int(action_data.get("id")))
            except (TypeError, ValueError):
                pass
    actions = {
        action.id: action
        for action in (
            await db.scalars(
                select(AgentAction).where(
                    AgentAction.user_id == user.id,
                    AgentAction.id.in_(action_ids),
                )
            )
        ).all()
    } if action_ids else {}
    return ChatSessionDetailOut(
        session=ChatSessionOut.model_validate(session),
        messages=[_message_out(message, actions) for message in messages],
    )


async def _create_agent_user_message(
    db: AsyncSession,
    session: ChatSession,
    payload: ChatRequest,
) -> tuple[ChatMessage, str, str | None]:
    content, source_text = _prepare_agent_input(payload.content)
    user_message = ChatMessage(
        session_id=session.id,
        role="user",
        content=content,
        source_text=source_text,
        extra=(
            {
                "kind": "agent_input",
                "attachment": {
                    "type": "pasted_text",
                    "characters": len(source_text),
                },
            }
            if source_text
            else None
        ),
    )
    db.add(user_message)
    await db.flush()
    session.updated_at = utc_now()
    await db.commit()
    await db.refresh(user_message)
    return user_message, content, source_text


def _agent_initial_state(
    *,
    content: str,
    source_text: str | None,
    user_message: ChatMessage,
    db: AsyncSession,
    user: User,
    session: ChatSession,
    status_callback: Any = None,
) -> AgentLoopState:
    return {
        "content": content,
        "source_message_id": user_message.id if source_text else None,
        "source_characters": len(source_text or ""),
        "observations": [],
        "db": db,
        "user": user,
        "session": session,
        "status_callback": status_callback,
    }


def _agent_result(state: AgentLoopState) -> tuple[str, dict]:
    reply = (
        state.get("reply")
        if state.get("tool") == "finish"
        else state.get("last_reply") or state.get("reply")
    ) or "处理完成。"
    extra = dict(state.get("last_extra") or {"result_type": "message"})
    extra["steps"] = state.get("steps", 0)
    return reply, extra


def _agent_answer_messages(extra: dict) -> list[dict[str, str]]:
    system = (
        "优先根据用户知识回答，引用使用 [知识#ID]。"
        "知识不足时补充通用知识并明确标记“模型补充（非知识库）”。"
        "不要虚构知识库内容。"
    )
    if extra.get("wants_similar"):
        system += (
            "\n用户明确要求附上相似或关联知识。请在回答后列出额外相似知识点，"
            "并区分用于回答的知识和补充推荐。"
        )
    return [
        {"role": "system", "content": system},
        {
            "role": "user",
            "content": f"{extra.get('query', '')}\n\n{extra.get('context', '')}",
        },
    ]


def _agent_answer_extra(extra: dict, answer: str) -> dict:
    result = {
        "result_type": "answer",
        "citations": extra.get("citations"),
        "retrieval": extra.get("retrieval"),
        "steps": extra.get("steps", 0),
    }
    if not answer.strip():
        result["result_type"] = "error"
    return result


async def _complete_agent_answer(state: AgentLoopState) -> tuple[str, dict]:
    reply, extra = _agent_result(state)
    if extra.get("result_type") != "knowledge_context":
        return reply, extra
    answer = await chat_text(_agent_answer_messages(extra))
    return answer, _agent_answer_extra(extra, answer)


async def _store_agent_reply(
    db: AsyncSession,
    *,
    session: ChatSession,
    user: User,
    user_message: ChatMessage,
    content: str,
    reply: str,
    extra: dict,
) -> ChatMessage:
    assistant_message = ChatMessage(
        session_id=session.id,
        role="assistant",
        content=reply,
        citations=extra.get("citations"),
        extra={"kind": "agent", **extra},
    )
    db.add(assistant_message)
    await db.flush()
    if extra.get("citations"):
        await _record_query_links(
            db,
            user.id,
            session.id,
            user_message.id,
            content,
            extra["citations"],
        )
    session.updated_at = utc_now()
    await db.commit()
    await db.refresh(assistant_message)
    return assistant_message


@router.post("/sessions/{session_id}/agent", response_model=ChatMessageOut)
async def agent_message(
    session_id: int,
    payload: ChatRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ChatMessage:
    session = await _owned_session(db, session_id, user.id)
    user_message, content, source_text = await _create_agent_user_message(
        db,
        session,
        payload,
    )

    try:
        state = await agent_graph.ainvoke(
            _agent_initial_state(
                content=content,
                source_text=source_text,
                user_message=user_message,
                db=db,
                user=user,
                session=session,
            )
        )
        reply, extra = await _complete_agent_answer(state)
    except Exception as exc:
        reply = f"操作失败：{str(exc)[:300]}"
        extra = {"result_type": "error"}

    return await _store_agent_reply(
        db,
        session=session,
        user=user,
        user_message=user_message,
        content=content,
        reply=reply,
        extra=extra,
    )


@router.post("/sessions/{session_id}/agent/stream")
async def agent_message_stream(
    session_id: int,
    payload: ChatRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    session = await _owned_session(db, session_id, user.id)
    user_message, content, source_text = await _create_agent_user_message(
        db,
        session,
        payload,
    )

    async def generate() -> AsyncIterator[str]:
        status_queue: asyncio.Queue[tuple[str, dict]] = asyncio.Queue()

        async def status_callback(data: dict) -> None:
            await status_queue.put(("status", data))

        async def run_graph() -> None:
            try:
                state = await agent_graph.ainvoke(
                    _agent_initial_state(
                        content=content,
                        source_text=source_text,
                        user_message=user_message,
                        db=db,
                        user=user,
                        session=session,
                        status_callback=status_callback,
                    )
                )
                await status_queue.put(("result", {"state": state}))
            except Exception as exc:
                await status_queue.put(("error", {"message": str(exc)[:500]}))
            finally:
                await status_queue.put(("done", {}))

        initial = {
            "stage": "received",
            "message": "已接收请求，正在分析",
            "step": 0,
        }
        yield f"event: status\ndata: {json.dumps(initial, ensure_ascii=False)}\n\n"
        task = asyncio.create_task(run_graph())
        try:
            while True:
                try:
                    kind, event_data = await asyncio.wait_for(
                        status_queue.get(),
                        timeout=10,
                    )
                except TimeoutError:
                    yield "event: ping\ndata: {}\n\n"
                    continue

                if kind == "status":
                    yield (
                        "event: status\n"
                        f"data: {json.dumps(event_data, ensure_ascii=False)}\n\n"
                    )
                elif kind == "result":
                    state = event_data["state"]
                    reply, extra = _agent_result(state)
                    if extra.get("result_type") == "knowledge_context":
                        yield (
                            "event: status\n"
                            f"data: {json.dumps({'stage': 'answering', 'message': '正在生成回答', 'step': state.get('steps', 0)}, ensure_ascii=False)}\n\n"
                        )
                        answer = ""
                        try:
                            async for token in stream_chat(
                                _agent_answer_messages(extra)
                            ):
                                answer += token
                                yield (
                                    "event: token\n"
                                    f"data: {json.dumps({'text': token}, ensure_ascii=False)}\n\n"
                                )
                            extra = _agent_answer_extra(extra, answer)
                            reply = answer
                        except Exception as exc:
                            reply = f"回答生成失败：{str(exc)[:300]}"
                            extra = {"result_type": "error"}
                            yield (
                                "event: error\n"
                                f"data: {json.dumps({'message': reply}, ensure_ascii=False)}\n\n"
                            )
                    assistant_message = await _store_agent_reply(
                        db,
                        session=session,
                        user=user,
                        user_message=user_message,
                        content=content,
                        reply=reply,
                        extra=extra,
                    )
                    yield (
                        "event: result\n"
                        f"data: {json.dumps({'message_id': assistant_message.id}, ensure_ascii=False)}\n\n"
                    )
                elif kind == "error":
                    extra = {"result_type": "error"}
                    reply = f"操作失败：{event_data['message'] or '未知错误'}"
                    assistant_message = await _store_agent_reply(
                        db,
                        session=session,
                        user=user,
                        user_message=user_message,
                        content=content,
                        reply=reply,
                        extra=extra,
                    )
                    yield (
                        "event: error\n"
                        f"data: {json.dumps({'message': reply, 'message_id': assistant_message.id}, ensure_ascii=False)}\n\n"
                    )
                elif kind == "done":
                    return
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


async def _execute_confirmed_action(
    db: AsyncSession,
    user: User,
    action: AgentAction,
) -> dict:
    args = action.payload
    if action.action_type == "approve_review":
        from app.api.knowledge import approve_job

        job = await approve_job(int(args["job_id"]), user, db)
        return {"job_id": job.id, "status": job.status}
    if action.action_type == "reject_review":
        job = await db.get(IngestJob, int(args["job_id"]))
        if not job or job.user_id != user.id:
            raise ValueError("审核批次不存在")
        job.status = "failed"
        job.stage = "rejected"
        job.error = "用户拒绝了该审核批次"
        job.completed_at = utc_now()
        return {"job_id": job.id, "status": job.status}
    if action.action_type == "delete_knowledge":
        item = await db.get(KnowledgeItem, int(args["entry_id"]))
        if not item or item.user_id != user.id:
            raise ValueError("知识不存在")
        item.deleted_at = utc_now()
        return {"entry_id": item.id, "deleted": True}
    if action.action_type == "update_knowledge":
        from app.api.knowledge import update_knowledge
        from app.schemas.knowledge import KnowledgeUpdate

        fields = {
            key: args[key]
            for key in ("title", "content", "summary", "type_id", "tags", "content_format")
            if key in args
        }
        item = await update_knowledge(
            int(args["entry_id"]),
            KnowledgeUpdate(**fields),
            user,
            db,
        )
        return {"entry_id": item.id, "title": item.title}
    if action.action_type == "delete_type":
        from app.api.knowledge import delete_type_with_strategy
        from app.schemas.knowledge import TypeDeleteInput

        await delete_type_with_strategy(
            int(args["type_id"]),
            TypeDeleteInput(
                knowledge_action=args.get("knowledge_action", "unclassify"),
                target_type_id=args.get("target_type_id"),
            ),
            user,
            db,
        )
        return {"type_id": int(args["type_id"]), "deleted": True}
    if action.action_type == "merge_types":
        from app.api.knowledge import merge_types
        from app.schemas.knowledge import TypeMergeInput

        kind = await merge_types(
            TypeMergeInput(
                source_id=int(args["source_id"]),
                target_id=int(args["target_id"]),
            ),
            user,
            db,
        )
        return {"type_id": kind.id, "name": kind.name}
    if action.action_type == "rename_type":
        from app.api.knowledge import update_type
        from app.schemas.knowledge import KnowledgeTypeUpdate

        kind = await update_type(
            int(args["type_id"]),
            KnowledgeTypeUpdate(name=str(args["new_name"])),
            user,
            db,
        )
        return {"type_id": kind.id, "name": kind.name}
    if action.action_type == "delete_wrong_question":
        wrong = await db.get(WrongQuestion, int(args["wrong_id"]))
        if (
            not wrong
            or wrong.user_id != user.id
            or wrong.deleted_at is not None
        ):
            raise ValueError("错题不存在")
        wrong.deleted_at = utc_now()
        return {"wrong_id": wrong.id, "deleted": True}
    raise ValueError("不支持的动作")


@router.get("/actions/pending", response_model=list[AgentActionOut])
async def list_pending_agent_actions(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[AgentAction]:
    return list(
        (
            await db.scalars(
                select(AgentAction)
                .where(
                    AgentAction.user_id == user.id,
                    AgentAction.status == "pending_confirmation",
                )
                .order_by(AgentAction.created_at.desc())
                .limit(30)
            )
        ).all()
    )


@router.post("/actions/{action_id}/confirm", response_model=AgentActionOut)
async def confirm_agent_action(
    action_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AgentAction:
    action = await db.get(AgentAction, action_id)
    if not action or action.user_id != user.id:
        raise HTTPException(status_code=404, detail="待确认动作不存在")
    if action.status != "pending_confirmation":
        raise HTTPException(status_code=409, detail="该动作已经处理")
    action.status = "executing"
    await db.commit()
    try:
        action.result = await _execute_confirmed_action(db, user, action)
        action.status = "completed"
        action.executed_at = utc_now()
        await db.commit()
    except Exception as exc:
        await db.rollback()
        action = await db.get(AgentAction, action_id)
        if action:
            action.status = "failed"
            action.error = str(exc)[:1000]
            action.executed_at = utc_now()
            await db.commit()
        raise HTTPException(status_code=409, detail=str(exc))
    await db.refresh(action)
    return action


@router.post("/actions/{action_id}/reject", response_model=AgentActionOut)
async def reject_agent_action(
    action_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AgentAction:
    action = await db.get(AgentAction, action_id)
    if not action or action.user_id != user.id:
        raise HTTPException(status_code=404, detail="待确认动作不存在")
    if action.status != "pending_confirmation":
        raise HTTPException(status_code=409, detail="该动作已经处理")
    action.status = "rejected"
    await db.commit()
    await db.refresh(action)
    return action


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

    user_message = ChatMessage(
        session_id=session.id,
        role="user",
        content=payload.content,
    )
    db.add(user_message)
    await db.flush()
    user_message_id = user_message.id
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
                assistant_message = ChatMessage(
                    session_id=session.id,
                    role="assistant",
                    content=answer,
                    citations=citations,
                )
                stream_db.add(assistant_message)
                await stream_db.flush()
                await _record_query_links(
                    stream_db,
                    session.user_id,
                    session.id,
                    user_message_id,
                    payload.content,
                    citations,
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


async def _owned_question(
    db: AsyncSession,
    question_id: int,
    user_id: int,
) -> QuizQuestion:
    question = await db.get(QuizQuestion, question_id)
    if not question or question.user_id != user_id:
        raise HTTPException(status_code=404, detail="题目不存在")
    return question


async def _pending_quiz_question(
    db: AsyncSession,
    session_id: int,
    user_id: int,
) -> QuizQuestion | None:
    question = await db.scalar(
        select(QuizQuestion)
        .where(
            QuizQuestion.user_id == user_id,
            QuizQuestion.session_id == session_id,
        )
        .order_by(QuizQuestion.created_at.desc())
        .limit(1)
    )
    if question is None:
        return None
    active_since = question.last_used_at or question.created_at
    attempt_id = await db.scalar(
        select(QuizAttempt.id)
        .where(
            QuizAttempt.question_id == question.id,
            QuizAttempt.created_at >= active_since,
        )
        .limit(1)
    )
    return None if attempt_id else question


async def _score_quiz_answer(
    db: AsyncSession,
    user: User,
    question: QuizQuestion,
    user_answer: str,
) -> QuizAnswerOut:
    if question.question_type in {"mcq", "fill_blank"}:
        normalized_answer = user_answer
        if question.question_type == "mcq" and len(question.answer) == 1:
            normalized_answer = normalized_answer.strip()[:1]
        is_correct = (
            _normalize_answer(normalized_answer)
            == _normalize_answer(question.answer)
        )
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
                f"用户答案：{user_answer}"
            ),
        )
        score = max(0, min(100, int(result.get("score", 0))))
        is_correct = bool(result.get("is_correct", score >= 70))
        feedback = str(result.get("feedback") or "已完成评分")

    attempt = QuizAttempt(
        user_id=user.id,
        question_id=question.id,
        user_answer=user_answer,
        is_correct=is_correct,
        score=score,
        feedback=feedback,
    )
    db.add(attempt)
    await db.flush()

    if not is_correct:
        wrong = await db.scalar(
            select(WrongQuestion).where(
                WrongQuestion.user_id == user.id,
                WrongQuestion.question_id == question.id,
                WrongQuestion.deleted_at.is_(None),
            )
        )
        if wrong:
            wrong.user_answer = user_answer
            wrong.feedback = feedback
            wrong.updated_at = utc_now()
        else:
            db.add(
                WrongQuestion(
                    user_id=user.id,
                    question_id=question.id,
                    user_answer=user_answer,
                    feedback=feedback,
                    difficulty=question.difficulty,
                )
            )
    return QuizAnswerOut(
        attempt_id=attempt.id,
        is_correct=is_correct,
        score=score,
        feedback=feedback,
        correct_answer=question.answer,
    )


async def _ensure_question_explanation(
    question: QuizQuestion,
) -> str:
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
    return question.explanation


async def _generate_question(
    user_id: int,
    session_id: int,
    question_type: str | None = None,
) -> QuizQuestion:
    async with async_session() as db:
        recycled = await db.scalar(
            select(QuizQuestion)
            .where(QuizQuestion.user_id == user_id)
            .order_by(QuizQuestion.last_used_at.asc(), func.rand())
            .limit(1)
        )
        if recycled:
            recycled.session_id = session_id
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

    question_type = question_type or random.choice(
        ["mcq", "fill_blank", "short_answer"]
    )
    source_text = await load_entry_search_text_map(
        [source.id for source in sources]
    )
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
            + "\n\n".join(
                source_text.get(item.id, item.content)
                for item in sources
            )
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
    question = await _owned_question(db, question_id, user.id)
    result = await _score_quiz_answer(db, user, question, payload.answer)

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
            content=f"得分：{result.score}。{result.feedback}",
            extra={
                "kind": "quiz_result",
                "question_id": question.id,
                "is_correct": result.is_correct,
                "score": result.score,
            },
        )
    )
    session.updated_at = utc_now()

    await db.commit()
    return result


@router.post("/questions/{question_id}/explanation", response_model=ExplanationOut)
async def question_explanation(
    question_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ExplanationOut:
    question = await _owned_question(db, question_id, user.id)
    missing_explanation = not question.explanation
    explanation = await _ensure_question_explanation(question)
    if missing_explanation:
        session = await db.get(ChatSession, question.session_id)
        db.add(
            ChatMessage(
                session_id=question.session_id,
                role="assistant",
                content=f"题目详解：{explanation}",
                extra={"kind": "quiz_explanation", "question_id": question.id},
            )
        )
        if session:
            session.updated_at = utc_now()
        await db.commit()
    return ExplanationOut(explanation=explanation)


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
