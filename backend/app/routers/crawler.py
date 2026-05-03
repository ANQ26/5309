from typing import List, Optional, Dict, Any
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, status, BackgroundTasks
from fastapi.responses import StreamingResponse
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession
import asyncio

from app.database import get_db
from app.models import CrawlTask, KnowledgeItem
from app.schemas import (
    CrawlTaskCreate,
    CrawlTaskResponse,
    TaskStatus,
    KnowledgeItemCreate,
    ContentType,
    SourceType,
)
from app.services.auth_service import get_current_user_id
from app.services.crawler_service import crawler_service
from app.services.vector_store_service import vector_store_service
from app.services.llm_service import llm_service
from app.config import settings

router = APIRouter()

crawl_progress: Dict[str, Dict[str, Any]] = {}


async def process_crawl_task(
    task_id: str,
    user_id: str,
    url: str,
    keywords: List[str],
    max_depth: int,
    db: AsyncSession,
):
    from sqlalchemy import update

    try:
        await db.execute(
            update(CrawlTask)
            .where(CrawlTask.id == task_id)
            .values(
                status=TaskStatus.PROCESSING.value,
                started_at=datetime.utcnow(),
            )
        )
        await db.commit()

        crawl_progress[task_id] = {
            "status": TaskStatus.PROCESSING.value,
            "crawled": 0,
            "queued": 0,
            "total": 0,
        }

        async def progress_callback(crawled: int, queued: int, total: int):
            crawl_progress[task_id].update({
                "crawled": crawled,
                "queued": queued,
                "total": total,
            })

            await db.execute(
                update(CrawlTask)
                .where(CrawlTask.id == task_id)
                .values(
                    pages_crawled=crawled,
                    pages_queued=queued,
                    progress=int((crawled / max(total, 1)) * 100),
                )
            )
            await db.commit()

        results = await crawler_service.crawl(
            start_url=url,
            max_depth=max_depth,
            keywords=keywords if keywords else None,
            progress_callback=progress_callback,
        )

        knowledge_items_data = []
        for result in results:
            if not result.get("content") or len(result["content"]) < 100:
                continue

            title = result.get("title") or "未命名文章"
            content = result["content"]
            source_url = result.get("source_url") or url

            try:
                summary = await llm_service.summarize_text(content)
                key_insights = await llm_service.extract_key_insights(content)

                item = KnowledgeItem(
                    user_id=user_id,
                    title=title,
                    content=content,
                    content_type=ContentType.ARTICLE.value,
                    source_url=source_url,
                    source_type=SourceType.WEBSITE.value,
                    tags=[],
                    categories=[],
                    summary=summary,
                    key_insights=key_insights,
                    is_processed=True,
                    processing_status=TaskStatus.COMPLETED.value,
                )
                db.add(item)
                await db.flush()

                knowledge_items_data.append({
                    "id": item.id,
                    "title": item.title,
                    "content": item.content,
                    "metadata": {
                        "content_type": item.content_type,
                        "source_type": item.source_type,
                        "source_url": source_url,
                    },
                })

            except Exception as e:
                import logging
                logging.error(f"处理抓取内容失败: {e}")

        if knowledge_items_data:
            await vector_store_service.batch_add_knowledge_items(
                user_id=user_id,
                items=knowledge_items_data,
            )

        await db.execute(
            update(CrawlTask)
            .where(CrawlTask.id == task_id)
            .values(
                status=TaskStatus.COMPLETED.value,
                pages_crawled=len(results),
                progress=100,
                completed_at=datetime.utcnow(),
                result_summary={
                    "total_pages": len(results),
                    "knowledge_items_created": len(knowledge_items_data),
                    "keywords": keywords,
                },
            )
        )
        await db.commit()

        crawl_progress[task_id]["status"] = TaskStatus.COMPLETED.value

    except Exception as e:
        import logging
        logging.error(f"抓取任务失败: {e}")

        await db.execute(
            update(CrawlTask)
            .where(CrawlTask.id == task_id)
            .values(
                status=TaskStatus.FAILED.value,
                error_message=str(e),
                completed_at=datetime.utcnow(),
            )
        )
        await db.commit()

        crawl_progress[task_id]["status"] = TaskStatus.FAILED.value
        crawl_progress[task_id]["error"] = str(e)


@router.post("/start", response_model=CrawlTaskResponse, status_code=status.HTTP_202_ACCEPTED)
async def start_crawl(
    crawl_data: CrawlTaskCreate,
    background_tasks: BackgroundTasks,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    task = CrawlTask(
        user_id=user_id,
        url=crawl_data.url,
        keywords=crawl_data.keywords,
        max_depth=crawl_data.max_depth,
        status=TaskStatus.PENDING.value,
        progress=0,
        pages_crawled=0,
        pages_queued=0,
    )
    db.add(task)
    await db.commit()
    await db.refresh(task)

    background_tasks.add_task(
        process_crawl_task,
        task_id=task.id,
        user_id=user_id,
        url=crawl_data.url,
        keywords=crawl_data.keywords or [],
        max_depth=crawl_data.max_depth,
        db=db,
    )

    return task


@router.get("/tasks", response_model=List[CrawlTaskResponse])
async def list_crawl_tasks(
    skip: int = 0,
    limit: int = 20,
    status: Optional[TaskStatus] = None,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    query = select(CrawlTask).where(CrawlTask.user_id == user_id)

    if status:
        query = query.where(CrawlTask.status == status.value)

    query = query.order_by(desc(CrawlTask.created_at)).offset(skip).limit(limit)

    result = await db.execute(query)
    tasks = result.scalars().all()

    return tasks


@router.get("/tasks/{task_id}", response_model=CrawlTaskResponse)
async def get_crawl_task(
    task_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(CrawlTask).where(
            CrawlTask.id == task_id,
            CrawlTask.user_id == user_id,
        )
    )
    task = result.scalar_one_or_none()

    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="抓取任务不存在",
        )

    return task


@router.get("/tasks/{task_id}/progress")
async def get_crawl_progress(
    task_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(CrawlTask).where(
            CrawlTask.id == task_id,
            CrawlTask.user_id == user_id,
        )
    )
    task = result.scalar_one_or_none()

    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="抓取任务不存在",
        )

    progress = crawl_progress.get(task_id, {
        "status": task.status,
        "crawled": task.pages_crawled,
        "queued": task.pages_queued,
        "total": 0,
    })

    return {
        "task_id": task_id,
        "status": task.status,
        "progress": task.progress,
        "pages_crawled": task.pages_crawled,
        "pages_queued": task.pages_queued,
        "details": progress,
    }


@router.post("/single-url")
async def crawl_single_url(
    url: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    result = await crawler_service.crawl_single(url)

    if not result:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="无法抓取该URL的内容",
        )

    if not result.get("content") or len(result["content"]) < 100:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="抓取的内容过少",
        )

    title = result.get("title") or "未命名文章"
    content = result["content"]

    try:
        summary = await llm_service.summarize_text(content)
        key_insights = await llm_service.extract_key_insights(content)

        item = KnowledgeItem(
            user_id=user_id,
            title=title,
            content=content,
            content_type=ContentType.ARTICLE.value,
            source_url=url,
            source_type=SourceType.WEBSITE.value,
            tags=[],
            categories=[],
            summary=summary,
            key_insights=key_insights,
            is_processed=True,
            processing_status=TaskStatus.COMPLETED.value,
        )
        db.add(item)
        await db.flush()

        await vector_store_service.add_knowledge_item(
            user_id=user_id,
            item_id=item.id,
            title=item.title,
            content=item.content,
            metadata={
                "content_type": item.content_type,
                "source_type": item.source_type,
                "source_url": url,
            },
        )

        await db.commit()
        await db.refresh(item)

        return {
            "success": True,
            "knowledge_item_id": item.id,
            "title": item.title,
            "summary": item.summary,
        }

    except Exception as e:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"处理内容失败: {str(e)}",
        )
