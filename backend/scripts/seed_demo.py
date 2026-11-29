import asyncio
import os

from sqlalchemy import select

from app.database import async_session, engine, init_db
from app.models.knowledge import IngestJob, KnowledgeItem, Notification
from app.models.users import User
from app.security import hash_password
from app.services.taxonomy import ensure_type


DEMO_KNOWLEDGE = [
    (
        "RAG 为什么要分块",
        "RAG 的上下文窗口有限。分块可以让检索只返回与问题最相关的内容，"
        "同时降低无关上下文带来的 Token 消耗。分块边界应尽量保持段落、"
        "问答对和标题的完整性。",
        "RAG",
        "note",
    ),
    (
        "什么是 Agent 工具调用",
        "Agent 根据用户目标选择一个或多个工具。工具参数应经过校验，"
        "高风险写操作在正式执行前需要用户确认。",
        "Agent",
        "qa",
    ),
    (
        "MySQL MVCC 的作用",
        "MVCC 通过版本链和 Read View 提供一致性读，使普通 SELECT "
        "可以在不加锁的情况下读取事务开始时的数据快照。",
        "MySQL",
        "qa",
    ),
    (
        "标题为什么要和正文绑定",
        "标题、问题与主体内容应属于同一个知识单元。切块时如果只在标题后"
        "按固定长度截断，可能生成只有标题或只有正文的无效知识点。",
        "RAG",
        "note",
    ),
    (
        "为什么需要任务状态",
        "长文本处理需要异步执行，并持续记录阶段、进度、Token 和错误。"
        "前端刷新或切换页面后仍然可以根据任务 ID 恢复状态。",
        "Agent",
        "note",
    ),
]

DEMO_DRAFTS = [
    (
        "向量检索与关键词检索如何配合",
        "向量检索擅长发现语义相近内容，关键词检索对专有名词和精确字段更稳定。"
        "生产系统通常结合两路结果进行融合排序。",
        "RAG",
        "note",
    ),
    (
        "批量审核解决了什么问题",
        "批量审核把分类、删除、通过和 AI 修订从逐条请求变成批量动作，"
        "减少重复操作，也降低后端请求次数。",
        "Agent",
        "note",
    ),
]


async def seed() -> None:
    await init_db()
    email = os.getenv("DEMO_EMAIL", "demo@example.com").strip().lower()
    username = os.getenv("DEMO_USERNAME", "demo").strip()
    password = os.getenv("DEMO_PASSWORD", "Demo123456!")

    async with async_session() as db:
        user = await db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(
                email=email,
                username=username,
                password_hash=hash_password(password),
                email_verified=True,
                is_active=True,
            )
            db.add(user)
            await db.flush()
        else:
            user.username = username
            user.password_hash = hash_password(password)
            user.email_verified = True
            user.is_active = True

        types = {
            name: await ensure_type(db, user.id, name)
            for name in ("RAG", "Agent", "MySQL")
        }

        existing_titles = set(
            (
                await db.scalars(
                    select(KnowledgeItem.title).where(
                        KnowledgeItem.user_id == user.id,
                        KnowledgeItem.deleted_at.is_(None),
                    )
                )
            ).all()
        )
        for title, content, type_name, content_format in DEMO_KNOWLEDGE:
            if title in existing_titles:
                continue
            kind = types[type_name]
            db.add(
                KnowledgeItem(
                    user_id=user.id,
                    type_id=kind.id if kind else None,
                    title=title,
                    content=content,
                    content_format=content_format,
                    summary=content[:80],
                    status="approved",
                )
            )

        job = await db.scalar(
            select(IngestJob).where(
                IngestJob.user_id == user.id,
                IngestJob.original_name == "README demo seed",
            )
        )
        if job is None:
            job = IngestJob(
                user_id=user.id,
                kind="text",
                original_name="README demo seed",
                input_text="演示待审核知识",
                status="pending_review",
                stage="pending_review",
                progress=100,
                draft_count=len(DEMO_DRAFTS),
            )
            db.add(job)
            await db.flush()
            for title, content, type_name, content_format in DEMO_DRAFTS:
                kind = types[type_name]
                db.add(
                    KnowledgeItem(
                        user_id=user.id,
                        source_job_id=job.id,
                        type_id=kind.id if kind else None,
                        title=title,
                        content=content,
                        content_format=content_format,
                        summary=content[:80],
                        status="pending_review",
                    )
                )
            db.add(
                Notification(
                    user_id=user.id,
                    kind="knowledge_review",
                    title="演示审核批次已就绪",
                    message="打开审核中心体验批量分类、删除和确认入库。",
                    related_id=job.id,
                )
            )

        await db.commit()
        print(f"Demo account ready: {email}")

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(seed())

