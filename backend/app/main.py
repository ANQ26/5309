from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from app.config import settings
from app.routers import (
    auth,
    knowledge,
    crawler,
    rag,
    review,
    user,
    mindmap,
)
from app.database import init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(f"启动 {settings.APP_NAME} v{settings.APP_VERSION}")
    await init_db()
    logger.info("数据库初始化完成")
    yield
    logger.info("应用关闭")


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="多模态大模型自适应语义知识内化系统 - 支持资讯抓取、RAG搜索、主动回忆测试、AI私有化问答",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix="/api/auth", tags=["认证"])
app.include_router(user.router, prefix="/api/users", tags=["用户管理"])
app.include_router(knowledge.router, prefix="/api/knowledge", tags=["知识库"])
app.include_router(crawler.router, prefix="/api/crawler", tags=["资讯抓取"])
app.include_router(rag.router, prefix="/api/rag", tags=["RAG搜索"])
app.include_router(review.router, prefix="/api/review", tags=["主动回忆复习"])
app.include_router(mindmap.router, prefix="/api/mindmap", tags=["思维导图"])


@app.get("/")
async def root():
    return {
        "name": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "status": "running",
    }


@app.get("/health")
async def health_check():
    return {"status": "healthy"}
