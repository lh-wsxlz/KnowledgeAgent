import asyncio
import json
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import select

from app.database import async_session
from app.models.knowledge import IngestJob, IngestJobEvent


_events: dict[int, deque[dict[str, Any]]] = defaultdict(lambda: deque(maxlen=500))
_subscribers: dict[int, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)
_terminal_statuses = {"pending_review", "completed", "failed"}


async def publish(job_id: int, event: str, data: dict[str, Any]) -> None:
    message = str(data.get("message") or data.get("stage") or event)
    async with async_session() as db:
        record = IngestJobEvent(
            job_id=job_id,
            event=event,
            message=message,
            data=data,
        )
        db.add(record)
        await db.commit()
        await db.refresh(record)
    payload = {
        "id": record.id,
        "event": event,
        "data": {**data, "event_id": record.id, "message": message},
    }
    _events[job_id].append(payload)
    for queue in list(_subscribers[job_id]):
        queue.put_nowait(payload)


def _sse(payload: dict[str, Any]) -> dict[str, str]:
    return {
        "event": payload["event"],
        "data": json.dumps(payload["data"], ensure_ascii=False),
    }


async def stream_job_events(
    job_id: int,
    after_event_id: int = 0,
) -> AsyncIterator[dict[str, str]]:
    queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    _subscribers[job_id].add(queue)
    last_event_id = after_event_id
    try:
        async with async_session() as db:
            records = list(
                (
                    await db.scalars(
                        select(IngestJobEvent)
                        .where(
                            IngestJobEvent.job_id == job_id,
                            IngestJobEvent.id > after_event_id,
                        )
                        .order_by(IngestJobEvent.id)
                    )
                ).all()
            )
            job_status = await db.scalar(
                select(IngestJob.status).where(IngestJob.id == job_id)
            )

        for record in records:
            payload = {
                "id": record.id,
                "event": record.event,
                "data": {**record.data, "event_id": record.id, "message": record.message},
            }
            last_event_id = record.id
            yield _sse(payload)
            if payload["event"] in {"completed", "failed"}:
                return

        if job_status in _terminal_statuses and not records:
            return

        while True:
            try:
                payload = await asyncio.wait_for(queue.get(), timeout=15)
            except TimeoutError:
                yield {"event": "ping", "data": "{}"}
                continue
            if payload["id"] <= last_event_id:
                continue
            last_event_id = payload["id"]
            yield _sse(payload)
            if payload["event"] in {"completed", "failed"}:
                return
    finally:
        _subscribers[job_id].discard(queue)
