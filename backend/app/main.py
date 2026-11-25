import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import admin, assistant, auth, knowledge, notifications, users
from app.config import settings
from app.database import engine, init_db
from app.services.ai_client import close_client
from app.services.knowledge_pipeline import recover_interrupted_jobs


logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    print("[lifespan]:初始化中")
    if len(settings.SECRET_KEY) < 32:
        logger.warning("SECRET_KEY/JWT_SECRET 建议至少使用 32 个字符")
        
    await init_db()
    interrupted_count = await recover_interrupted_jobs()
    if interrupted_count:
        logger.warning("已清理 %s 个因服务重启中断的入库任务", interrupted_count)
    logger.info("数据库初始化完成")
    print("[lifespan]:初始化完毕")
    try:
        yield
    finally:
        await close_client()
        await engine.dispose()


app = FastAPI(
    title=settings.APP_NAME,
    debug=settings.DEBUG,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix="/api")
app.include_router(users.router, prefix="/api")
app.include_router(knowledge.router, prefix="/api")
app.include_router(assistant.router, prefix="/api")
app.include_router(notifications.router, prefix="/api")
app.include_router(admin.router, prefix="/api")


@app.get("/api/health", tags=["system"])
async def health() -> dict[str, str]:
    return {"status": "ok"}
