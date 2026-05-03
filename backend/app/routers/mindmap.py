from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import MindMap, KnowledgeItem
from app.schemas import (
    MindMapCreate,
    MindMapResponse,
)
from app.services.auth_service import get_current_user_id
from app.services.llm_service import llm_service

router = APIRouter()


@router.post("/generate", response_model=MindMapResponse)
async def generate_mindmap(
    mindmap_data: MindMapCreate,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    contents = []
    source_item_ids = []

    if mindmap_data.source_knowledge_item_ids:
        source_item_ids = mindmap_data.source_knowledge_item_ids
        items_result = await db.execute(
            select(KnowledgeItem).where(
                KnowledgeItem.id.in_(source_item_ids),
                KnowledgeItem.user_id == user_id,
            )
        )
        items = items_result.scalars().all()

        for item in items:
            content = f"标题: {item.title}\n"
            if item.summary:
                content += f"摘要: {item.summary}\n"
            content += f"内容: {item.content[:1000]}\n"
            contents.append(content)

    if not contents and mindmap_data.keywords:
        search_result = await db.execute(
            select(KnowledgeItem)
            .where(KnowledgeItem.user_id == user_id)
            .order_by(desc(KnowledgeItem.created_at))
            .limit(10)
        )
        recent_items = search_result.scalars().all()

        for item in recent_items:
            content = f"标题: {item.title}\n"
            if item.summary:
                content += f"摘要: {item.summary}\n"
            content += f"内容: {item.content[:800]}\n"
            contents.append(content)

    if not contents:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="没有找到可用的内容来生成思维导图",
        )

    try:
        structure = await llm_service.generate_mindmap_structure(
            title=mindmap_data.title,
            contents=contents,
            keywords=mindmap_data.keywords,
        )

        mindmap = MindMap(
            user_id=user_id,
            title=mindmap_data.title,
            description=mindmap_data.description,
            structure=structure,
            source_knowledge_item_ids=source_item_ids,
            is_generated=True,
            generated_from="ai",
        )
        db.add(mindmap)
        await db.commit()
        await db.refresh(mindmap)

        return mindmap

    except Exception as e:
        import logging
        logging.error(f"生成思维导图失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"生成思维导图失败: {str(e)}",
        )


@router.post("/from-knowledge-items", response_model=MindMapResponse)
async def generate_mindmap_from_items(
    item_ids: List[str],
    title: Optional[str] = None,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    items_result = await db.execute(
        select(KnowledgeItem).where(
            KnowledgeItem.id.in_(item_ids),
            KnowledgeItem.user_id == user_id,
        )
    )
    items = items_result.scalars().all()

    if not items:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="未找到指定的知识项",
        )

    contents = []
    for item in items:
        content = f"标题: {item.title}\n"
        if item.summary:
            content += f"摘要: {item.summary}\n"
        content += f"内容: {item.content[:1000]}\n"
        contents.append(content)

    final_title = title or f"思维导图: {items[0].title}"

    try:
        structure = await llm_service.generate_mindmap_structure(
            title=final_title,
            contents=contents,
            keywords=[],
        )

        mindmap = MindMap(
            user_id=user_id,
            title=final_title,
            description=f"基于 {len(items)} 个知识项生成的思维导图",
            structure=structure,
            source_knowledge_item_ids=item_ids,
            is_generated=True,
            generated_from="knowledge_items",
        )
        db.add(mindmap)
        await db.commit()
        await db.refresh(mindmap)

        return mindmap

    except Exception as e:
        import logging
        logging.error(f"生成思维导图失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"生成思维导图失败: {str(e)}",
        )


@router.get("", response_model=List[MindMapResponse])
async def list_mindmaps(
    skip: int = 0,
    limit: int = 20,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(MindMap)
        .where(MindMap.user_id == user_id)
        .order_by(desc(MindMap.updated_at))
        .offset(skip)
        .limit(limit)
    )
    mindmaps = result.scalars().all()

    return mindmaps


@router.get("/{mindmap_id}", response_model=MindMapResponse)
async def get_mindmap(
    mindmap_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(MindMap).where(
            MindMap.id == mindmap_id,
            MindMap.user_id == user_id,
        )
    )
    mindmap = result.scalar_one_or_none()

    if not mindmap:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="思维导图不存在",
        )

    return mindmap


@router.delete("/{mindmap_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_mindmap(
    mindmap_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(MindMap).where(
            MindMap.id == mindmap_id,
            MindMap.user_id == user_id,
        )
    )
    mindmap = result.scalar_one_or_none()

    if not mindmap:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="思维导图不存在",
        )

    await db.delete(mindmap)
    await db.commit()


@router.post("/{mindmap_id}/regenerate", response_model=MindMapResponse)
async def regenerate_mindmap(
    mindmap_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(MindMap).where(
            MindMap.id == mindmap_id,
            MindMap.user_id == user_id,
        )
    )
    mindmap = result.scalar_one_or_none()

    if not mindmap:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="思维导图不存在",
        )

    contents = []
    if mindmap.source_knowledge_item_ids:
        items_result = await db.execute(
            select(KnowledgeItem).where(
                KnowledgeItem.id.in_(mindmap.source_knowledge_item_ids),
                KnowledgeItem.user_id == user_id,
            )
        )
        items = items_result.scalars().all()

        for item in items:
            content = f"标题: {item.title}\n"
            if item.summary:
                content += f"摘要: {item.summary}\n"
            content += f"内容: {item.content[:1000]}\n"
            contents.append(content)

    if not contents:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="原知识项已不存在，无法重新生成",
        )

    try:
        structure = await llm_service.generate_mindmap_structure(
            title=mindmap.title,
            contents=contents,
            keywords=[],
        )

        mindmap.structure = structure
        await db.commit()
        await db.refresh(mindmap)

        return mindmap

    except Exception as e:
        import logging
        logging.error(f"重新生成思维导图失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"重新生成思维导图失败: {str(e)}",
        )
