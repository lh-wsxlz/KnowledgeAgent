from app.database import async_session
from app.models.knowledge import IngestJob
from app.services.events import publish


class KnowledgeJobState:
    """进程内任务的状态转换入口；持久化真相仍保存在 ingest_jobs。"""

    def __init__(self, job_id: int) -> None:
        self.job_id = job_id

    async def update(
        self,
        *,
        status: str | None = None,
        stage: str | None = None,
        progress: int | None = None,
        error: str | None = None,
        message: str | None = None,
    ) -> None:
        async with async_session() as db:
            job = await db.get(IngestJob, self.job_id)
            if not job:
                return
            if status is not None:
                job.status = status
            if stage is not None:
                job.stage = stage
            if progress is not None:
                job.progress = progress
            if error is not None:
                job.error = error
            await db.commit()
        await publish(
            self.job_id,
            "progress",
            {
                "status": status or "processing",
                "stage": stage,
                "progress": progress,
                "message": message or stage or "处理中",
            },
        )
