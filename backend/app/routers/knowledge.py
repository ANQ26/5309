from typing import List, Optional
from datetime import datetime, timedelta
from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy import select, desc, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import KnowledgeItem
from app.schemas import (
    KnowledgeItemCreate,
    KnowledgeItemUpdate,
    KnowledgeItemResponse,
    TaskStatus,
)
from app.services.auth_service import get_current_user_id
from app.services.vector_store_service import vector_store_service
from app.services.llm_service import llm_service
from app.config import settings

router = APIRouter()


@router.post("", response_model=KnowledgeItemResponse, status_code=status.HTTP_201_CREATED)
async def create_knowledge_item(
    item_data: KnowledgeItemCreate,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    item = KnowledgeItem(
        user_id=user_id,
        title=item_data.title,
        content=item_data.content,
        content_type=item_data.content_type.value,
        source_url=item_data.source_url,
        source_type=item_data.source_type.value,
        tags=item_data.tags,
        categories=item_data.categories,
        is_processed=False,
        processing_status=TaskStatus.PENDING.value,
        mastery_level=0,
        review_count=0,
        ebbinghaus_stage=0,
    )

    db.add(item)
    await db.flush()

    try:
        summary = await llm_service.summarize_text(item.content)
        item.summary = summary

        key_insights = await llm_service.extract_key_insights(item.content)
        item.key_insights = key_insights

        vector_id = await vector_store_service.add_knowledge_item(
            user_id=user_id,
            item_id=item.id,
            title=item.title,
            content=item.content,
            metadata={
                "content_type": item.content_type,
                "source_type": item.source_type,
                "tags": item.tags or [],
                "categories": item.categories or [],
            },
        )
        item.vector_id = vector_id

        item.is_processed = True
        item.processing_status = TaskStatus.COMPLETED.value

        first_interval = settings.EBBINGHAUS_INTERVALS[0] if settings.EBBINGHAUS_INTERVALS else 24
        item.next_review_at = datetime.utcnow() + timedelta(hours=first_interval)

    except Exception as e:
        item.processing_status = TaskStatus.FAILED.value
        import logging
        logging.error(f"处理知识项失败: {e}")

    await db.commit()
    await db.refresh(item)

    return item


@router.get("", response_model=List[KnowledgeItemResponse])
async def list_knowledge_items(
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    search: Optional[str] = None,
    tag: Optional[str] = None,
    category: Optional[str] = None,
    is_processed: Optional[bool] = None,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    query = select(KnowledgeItem).where(KnowledgeItem.user_id == user_id)

    if search:
        query = query.where(
            or_(
                KnowledgeItem.title.ilike(f"%{search}%"),
                KnowledgeItem.content.ilike(f"%{search}%"),
                KnowledgeItem.summary.ilike(f"%{search}%"),
            )
        )

    if tag:
        query = query.where(KnowledgeItem.tags.any(tag))

    if category:
        query = query.where(KnowledgeItem.categories.any(category))

    if is_processed is not None:
        query = query.where(KnowledgeItem.is_processed == is_processed)

    query = query.order_by(desc(KnowledgeItem.created_at)).offset(skip).limit(limit)

    result = await db.execute(query)
    items = result.scalars().all()

    return items


@router.get("/{item_id}", response_model=KnowledgeItemResponse)
async def get_knowledge_item(
    item_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(KnowledgeItem).where(
            KnowledgeItem.id == item_id,
            KnowledgeItem.user_id == user_id,
        )
    )
    item = result.scalar_one_or_none()

    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="知识项不存在",
        )

    return item


@router.put("/{item_id}", response_model=KnowledgeItemResponse)
async def update_knowledge_item(
    item_id: str,
    update_data: KnowledgeItemUpdate,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(KnowledgeItem).where(
            KnowledgeItem.id == item_id,
            KnowledgeItem.user_id == user_id,
        )
    )
    item = result.scalar_one_or_none()

    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="知识项不存在",
        )

    update_dict = update_data.model_dump(exclude_unset=True)

    content_changed = "content" in update_dict or "title" in update_dict

    for field, value in update_dict.items():
        setattr(item, field, value)

    if content_changed:
        try:
            if "content" in update_dict:
                summary = await llm_service.summarize_text(item.content)
                item.summary = summary

                key_insights = await llm_service.extract_key_insights(item.content)
                item.key_insights = key_insights

            await vector_store_service.update_knowledge_item(
                user_id=user_id,
                item_id=item.id,
                title=item.title,
                content=item.content,
                metadata={
                    "content_type": item.content_type,
                    "source_type": item.source_type,
                    "tags": item.tags or [],
                    "categories": item.categories or [],
                },
            )

            item.is_processed = True
            item.processing_status = TaskStatus.COMPLETED.value

        except Exception as e:
            import logging
            logging.error(f"更新知识项处理失败: {e}")

    await db.commit()
    await db.refresh(item)

    return item


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_knowledge_item(
    item_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(KnowledgeItem).where(
            KnowledgeItem.id == item_id,
            KnowledgeItem.user_id == user_id,
        )
    )
    item = result.scalar_one_or_none()

    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="知识项不存在",
        )

    await vector_store_service.delete_knowledge_item(user_id, item_id)

    await db.delete(item)
    await db.commit()
