from typing import List, Optional, Dict, Any
from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    status,
    Query,
    Body,
)
from fastapi.responses import PlainTextResponse
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import MindMap, KnowledgeItem
from app.schemas import (
    MindMapCreate,
    MindMapResponse,
)
from app.services.auth_service import get_current_user_id
from app.services.mindmap_service import (
    mindmap_service,
    MindMapStructureValidator,
    KnowledgeItemContentHelper,
)
from app.utils.validators import input_validator, ValidationError
from app.utils.errors import (
    AppError,
    ErrorCode,
    create_not_found_error,
    create_validation_error,
    create_rate_limit_error,
    create_duplicate_request_error,
    create_llm_error,
    log_error,
)
from app.utils.rate_limiter import (
    rate_limiter,
    RateLimitConfig,
    generate_request_signature,
)
from app.utils.logging import structured_logger, log_api_call

router = APIRouter()

MAX_LIST_LIMIT = 50
DEFAULT_LIST_LIMIT = 20
MAX_KNOWLEDGE_ITEMS = 20


def validate_mindmap_id(mindmap_id: str) -> str:
    if not mindmap_id or not mindmap_id.strip():
        raise create_validation_error(
            message="思维导图ID不能为空",
            field="mindmap_id",
            user_message="无效的思维导图ID",
        )
    return mindmap_id.strip()


async def get_mindmap_by_id(
    mindmap_id: str,
    user_id: str,
    db: AsyncSession,
) -> MindMap:
    validate_mindmap_id(mindmap_id)

    result = await db.execute(
        select(MindMap).where(
            MindMap.id == mindmap_id,
            MindMap.user_id == user_id,
        )
    )
    mindmap = result.scalar_one_or_none()

    if not mindmap:
        raise create_not_found_error(
            resource_type="思维导图",
            resource_id=mindmap_id,
        )

    return mindmap


async def get_knowledge_items_by_ids(
    item_ids: List[str],
    user_id: str,
    db: AsyncSession,
    max_count: int = MAX_KNOWLEDGE_ITEMS,
) -> List[KnowledgeItem]:
    validated_ids = input_validator.validate_ids(
        item_ids,
        field_name="知识项ID列表",
        max_count=max_count,
    )

    if not validated_ids:
        raise create_validation_error(
            message="没有有效的知识项ID",
            field="item_ids",
            user_message="请选择至少一个有效的知识项",
        )

    result = await db.execute(
        select(KnowledgeItem).where(
            KnowledgeItem.id.in_(validated_ids),
            KnowledgeItem.user_id == user_id,
        )
    )
    items = result.scalars().all()

    if not items:
        raise create_not_found_error(
            resource_type="知识项",
        )

    return items


@router.post("/generate", response_model=MindMapResponse)
@log_api_call(endpoint="/api/mindmap/generate", method="POST")
async def generate_mindmap(
    mindmap_data: MindMapCreate,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    try:
        rate_result = rate_limiter.check_rate_limit(
            user_id=user_id,
            endpoint="mindmap_generate",
            **RateLimitConfig.MINDMAP_GENERATE,
        )
        if not rate_result["allowed"]:
            raise create_rate_limit_error(retry_after=rate_result["reset_in"])

        request_signature = generate_request_signature(
            user_id=user_id,
            title=mindmap_data.title,
            source_ids=str(mindmap_data.source_knowledge_item_ids),
        )
        duplicate_check = rate_limiter.check_duplicate_request(
            user_id=user_id,
            request_signature=request_signature,
            ttl_seconds=120,
        )
        if duplicate_check["is_duplicate"]:
            raise create_duplicate_request_error(request_signature)

        try:
            validated_title = input_validator.validate_title(
                mindmap_data.title,
                field_name="思维导图标题",
            )
            validated_description = input_validator.validate_description(
                mindmap_data.description,
                field_name="思维导图描述",
            )
            validated_keywords = input_validator.validate_keywords(
                mindmap_data.keywords,
                field_name="关键词",
            )
        except ValidationError as e:
            raise create_validation_error(
                message=e.message,
                field=e.field,
                user_message=e.message,
            )

        items = []
        if mindmap_data.source_knowledge_item_ids:
            items = await get_knowledge_items_by_ids(
                item_ids=mindmap_data.source_knowledge_item_ids,
                user_id=user_id,
                db=db,
            )

        if not items and validated_keywords:
            result = await db.execute(
                select(KnowledgeItem)
                .where(KnowledgeItem.user_id == user_id)
                .order_by(desc(KnowledgeItem.created_at))
                .limit(10)
            )
            recent_items = result.scalars().all()

            for item in recent_items:
                if item.content and len(item.content.strip()) >= KnowledgeItemContentHelper.MIN_CONTENT_LENGTH:
                    items.append(item)
                    if len(items) >= 5:
                        break

        if not items:
            raise create_validation_error(
                message="没有找到可用的知识项来生成思维导图",
                field="source_knowledge_item_ids",
                user_message="请先添加知识项，或选择至少一个知识项来生成思维导图",
            )

        structured_logger.info(
            event="MINDMAP_GENERATE_START",
            message=f"开始生成思维导图: {validated_title}",
            user_id=user_id,
            extra={
                "title": validated_title,
                "knowledge_item_count": len(items),
                "keywords_count": len(validated_keywords),
            },
        )

        try:
            structure = await mindmap_service.generate_from_items(
                items=items,
                title=validated_title,
                keywords=validated_keywords,
            )
        except AppError:
            raise
        except Exception as e:
            structured_logger.error(
                event="MINDMAP_GENERATE_LLM_ERROR",
                message="LLM生成思维导图失败",
                user_id=user_id,
                exception=e,
            )
            raise create_llm_error(original_error=e)

        mindmap = MindMap(
            user_id=user_id,
            title=validated_title,
            description=validated_description,
            structure=structure,
            source_knowledge_item_ids=[item.id for item in items],
            is_generated=True,
            generated_from="ai",
        )
        db.add(mindmap)
        await db.commit()
        await db.refresh(mindmap)

        structured_logger.info(
            event="MINDMAP_GENERATE_SUCCESS",
            message=f"思维导图生成成功: {validated_title}",
            user_id=user_id,
            extra={
                "mindmap_id": mindmap.id,
                "title": validated_title,
            },
        )

        rate_limiter.mark_request_complete(
            user_id=user_id,
            request_signature=request_signature,
        )

        return mindmap

    except AppError as e:
        log_error(e, context={"user_id": user_id, "endpoint": "/api/mindmap/generate"})
        raise HTTPException(
            status_code=e.status_code,
            detail={
                "success": False,
                "error": {
                    "code": e.code.value,
                    "message": e.user_message,
                    "details": e.details,
                },
            },
        )


@router.post("/from-knowledge-items", response_model=MindMapResponse)
@log_api_call(endpoint="/api/mindmap/from-knowledge-items", method="POST")
async def generate_mindmap_from_items(
    item_ids: List[str] = Body(..., embed=True),
    title: Optional[str] = Body(None),
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    try:
        rate_result = rate_limiter.check_rate_limit(
            user_id=user_id,
            endpoint="mindmap_generate",
            **RateLimitConfig.MINDMAP_GENERATE,
        )
        if not rate_result["allowed"]:
            raise create_rate_limit_error(retry_after=rate_result["reset_in"])

        items = await get_knowledge_items_by_ids(
            item_ids=item_ids,
            user_id=user_id,
            db=db,
        )

        if title:
            try:
                final_title = input_validator.validate_title(title, field_name="标题")
            except ValidationError as e:
                raise create_validation_error(
                    message=e.message,
                    field=e.field,
                    user_message=e.message,
                )
        else:
            final_title = f"思维导图: {items[0].title}"

        structured_logger.info(
            event="MINDMAP_FROM_ITEMS_START",
            message=f"从知识项生成思维导图: {final_title}",
            user_id=user_id,
            extra={
                "title": final_title,
                "item_count": len(items),
            },
        )

        try:
            structure = await mindmap_service.generate_from_items(
                items=items,
                title=final_title,
                keywords=[],
            )
        except AppError:
            raise
        except Exception as e:
            structured_logger.error(
                event="MINDMAP_FROM_ITEMS_LLM_ERROR",
                message="从知识项生成思维导图失败",
                user_id=user_id,
                exception=e,
            )
            raise create_llm_error(original_error=e)

        mindmap = MindMap(
            user_id=user_id,
            title=final_title,
            description=f"基于 {len(items)} 个知识项生成的思维导图",
            structure=structure,
            source_knowledge_item_ids=[item.id for item in items],
            is_generated=True,
            generated_from="knowledge_items",
        )
        db.add(mindmap)
        await db.commit()
        await db.refresh(mindmap)

        structured_logger.info(
            event="MINDMAP_FROM_ITEMS_SUCCESS",
            message=f"从知识项生成思维导图成功: {final_title}",
            user_id=user_id,
            extra={"mindmap_id": mindmap.id},
        )

        return mindmap

    except AppError as e:
        log_error(e, context={"user_id": user_id, "endpoint": "/api/mindmap/from-knowledge-items"})
        raise HTTPException(
            status_code=e.status_code,
            detail={
                "success": False,
                "error": {
                    "code": e.code.value,
                    "message": e.user_message,
                    "details": e.details,
                },
            },
        )


@router.get("", response_model=List[MindMapResponse])
@log_api_call(endpoint="/api/mindmap", method="GET")
async def list_mindmaps(
    skip: int = Query(0, ge=0),
    limit: int = Query(DEFAULT_LIST_LIMIT, ge=1, le=MAX_LIST_LIMIT),
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    try:
        validated_skip, validated_limit = input_validator.validate_pagination(
            skip=skip,
            limit=limit,
            max_limit=MAX_LIST_LIMIT,
            default_limit=DEFAULT_LIST_LIMIT,
        )

        result = await db.execute(
            select(MindMap)
            .where(MindMap.user_id == user_id)
            .order_by(desc(MindMap.updated_at))
            .offset(validated_skip)
            .limit(validated_limit)
        )
        mindmaps = result.scalars().all()

        return mindmaps

    except AppError as e:
        log_error(e, context={"user_id": user_id, "endpoint": "/api/mindmap"})
        raise HTTPException(
            status_code=e.status_code,
            detail={
                "success": False,
                "error": {
                    "code": e.code.value,
                    "message": e.user_message,
                    "details": e.details,
                },
            },
        )


@router.get("/{mindmap_id}", response_model=MindMapResponse)
@log_api_call(endpoint="/api/mindmap/{id}", method="GET")
async def get_mindmap(
    mindmap_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    try:
        mindmap = await get_mindmap_by_id(mindmap_id, user_id, db)
        return mindmap

    except AppError as e:
        log_error(e, context={"user_id": user_id, "mindmap_id": mindmap_id})
        raise HTTPException(
            status_code=e.status_code,
            detail={
                "success": False,
                "error": {
                    "code": e.code.value,
                    "message": e.user_message,
                    "details": e.details,
                },
            },
        )


@router.delete("/{mindmap_id}", status_code=status.HTTP_204_NO_CONTENT)
@log_api_call(endpoint="/api/mindmap/{id}", method="DELETE")
async def delete_mindmap(
    mindmap_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    try:
        mindmap = await get_mindmap_by_id(mindmap_id, user_id, db)

        structured_logger.info(
            event="MINDMAP_DELETE",
            message=f"删除思维导图: {mindmap.title}",
            user_id=user_id,
            extra={"mindmap_id": mindmap_id, "title": mindmap.title},
        )

        await db.delete(mindmap)
        await db.commit()

    except AppError as e:
        log_error(e, context={"user_id": user_id, "mindmap_id": mindmap_id})
        raise HTTPException(
            status_code=e.status_code,
            detail={
                "success": False,
                "error": {
                    "code": e.code.value,
                    "message": e.user_message,
                    "details": e.details,
                },
            },
        )


@router.post("/{mindmap_id}/regenerate", response_model=MindMapResponse)
@log_api_call(endpoint="/api/mindmap/{id}/regenerate", method="POST")
async def regenerate_mindmap(
    mindmap_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    try:
        rate_result = rate_limiter.check_rate_limit(
            user_id=user_id,
            endpoint="mindmap_regenerate",
            **RateLimitConfig.MINDMAP_REGENERATE,
        )
        if not rate_result["allowed"]:
            raise create_rate_limit_error(retry_after=rate_result["reset_in"])

        mindmap = await get_mindmap_by_id(mindmap_id, user_id, db)

        items = []
        if mindmap.source_knowledge_item_ids:
            result = await db.execute(
                select(KnowledgeItem).where(
                    KnowledgeItem.id.in_(mindmap.source_knowledge_item_ids),
                    KnowledgeItem.user_id == user_id,
                )
            )
            items = result.scalars().all()

        if not items:
            raise create_validation_error(
                message="原知识项已不存在",
                field="source_knowledge_item_ids",
                user_message="原知识项已不存在，无法重新生成思维导图",
            )

        structured_logger.info(
            event="MINDMAP_REGENERATE_START",
            message=f"重新生成思维导图: {mindmap.title}",
            user_id=user_id,
            extra={"mindmap_id": mindmap_id},
        )

        try:
            structure = await mindmap_service.generate_from_items(
                items=items,
                title=mindmap.title,
                keywords=[],
            )
        except AppError:
            raise
        except Exception as e:
            structured_logger.error(
                event="MINDMAP_REGENERATE_LLM_ERROR",
                message="重新生成思维导图失败",
                user_id=user_id,
                exception=e,
            )
            raise create_llm_error(original_error=e)

        mindmap.structure = structure
        await db.commit()
        await db.refresh(mindmap)

        structured_logger.info(
            event="MINDMAP_REGENERATE_SUCCESS",
            message=f"重新生成思维导图成功: {mindmap.title}",
            user_id=user_id,
            extra={"mindmap_id": mindmap_id},
        )

        return mindmap

    except AppError as e:
        log_error(e, context={"user_id": user_id, "mindmap_id": mindmap_id})
        raise HTTPException(
            status_code=e.status_code,
            detail={
                "success": False,
                "error": {
                    "code": e.code.value,
                    "message": e.user_message,
                    "details": e.details,
                },
            },
        )


@router.get("/{mindmap_id}/export/{format}")
@log_api_call(endpoint="/api/mindmap/{id}/export", method="GET")
async def export_mindmap(
    mindmap_id: str,
    format: str = Query(..., pattern="^(json|markdown|md|opml|mermaid)$"),
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    try:
        mindmap = await get_mindmap_by_id(mindmap_id, user_id, db)

        structured_logger.info(
            event="MINDMAP_EXPORT",
            message=f"导出思维导图: {mindmap.title} 格式: {format}",
            user_id=user_id,
            extra={"mindmap_id": mindmap_id, "format": format},
        )

        exported_content = mindmap_service.export(
            structure=mindmap.structure,
            title=mindmap.title,
            format=format,
        )

        media_types = {
            "json": "application/json",
            "markdown": "text/markdown",
            "md": "text/markdown",
            "opml": "application/xml",
            "mermaid": "text/plain",
        }
        media_type = media_types.get(format.lower(), "text/plain")

        file_extensions = {
            "json": "json",
            "markdown": "md",
            "md": "md",
            "opml": "opml",
            "mermaid": "mmd",
        }
        ext = file_extensions.get(format.lower(), "txt")

        filename = f"{mindmap.title}.{ext}"

        return PlainTextResponse(
            content=exported_content,
            media_type=media_type,
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{filename}"
            },
        )

    except AppError as e:
        log_error(e, context={"user_id": user_id, "mindmap_id": mindmap_id, "format": format})
        raise HTTPException(
            status_code=e.status_code,
            detail={
                "success": False,
                "error": {
                    "code": e.code.value,
                    "message": e.user_message,
                    "details": e.details,
                },
            },
        )


@router.put("/{mindmap_id}/structure", response_model=MindMapResponse)
@log_api_call(endpoint="/api/mindmap/{id}/structure", method="PUT")
async def update_mindmap_structure(
    mindmap_id: str,
    structure: Dict[str, Any] = Body(...),
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    try:
        mindmap = await get_mindmap_by_id(mindmap_id, user_id, db)

        structured_logger.info(
            event="MINDMAP_UPDATE_STRUCTURE",
            message=f"更新思维导图结构: {mindmap.title}",
            user_id=user_id,
            extra={"mindmap_id": mindmap_id},
        )

        try:
            MindMapStructureValidator.validate(structure)
        except AppError:
            raise
        except Exception as e:
            raise create_validation_error(
                message=f"思维导图结构无效: {str(e)}",
                field="structure",
                user_message="思维导图结构格式无效，请检查数据",
            )

        normalized_structure = MindMapStructureValidator.normalize(structure)
        mindmap.structure = normalized_structure

        await db.commit()
        await db.refresh(mindmap)

        structured_logger.info(
            event="MINDMAP_UPDATE_STRUCTURE_SUCCESS",
            message=f"更新思维导图结构成功: {mindmap.title}",
            user_id=user_id,
            extra={"mindmap_id": mindmap_id},
        )

        return mindmap

    except AppError as e:
        log_error(e, context={"user_id": user_id, "mindmap_id": mindmap_id})
        raise HTTPException(
            status_code=e.status_code,
            detail={
                "success": False,
                "error": {
                    "code": e.code.value,
                    "message": e.user_message,
                    "details": e.details,
                },
            },
        )


@router.post("/{mindmap_id}/nodes/add", response_model=MindMapResponse)
@log_api_call(endpoint="/api/mindmap/{id}/nodes/add", method="POST")
async def add_mindmap_node(
    mindmap_id: str,
    parent_node_id: str = Body(...),
    new_node: Dict[str, Any] = Body(...),
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    try:
        mindmap = await get_mindmap_by_id(mindmap_id, user_id, db)

        if not new_node.get("id"):
            import uuid
            new_node["id"] = str(uuid.uuid4())

        if not new_node.get("text"):
            raise create_validation_error(
                message="节点文本不能为空",
                field="new_node.text",
                user_message="请输入节点文本",
            )

        try:
            new_structure = mindmap_service.add_node(
                structure=mindmap.structure,
                parent_node_id=parent_node_id,
                new_node=new_node,
            )
        except AppError:
            raise
        except Exception as e:
            raise create_validation_error(
                message=f"添加节点失败: {str(e)}",
                field="new_node",
                user_message="添加节点失败，请检查数据",
            )

        mindmap.structure = new_structure
        await db.commit()
        await db.refresh(mindmap)

        structured_logger.info(
            event="MINDMAP_ADD_NODE",
            message=f"添加节点成功: {mindmap.title}",
            user_id=user_id,
            extra={
                "mindmap_id": mindmap_id,
                "parent_node_id": parent_node_id,
                "new_node_id": new_node.get("id"),
            },
        )

        return mindmap

    except AppError as e:
        log_error(e, context={"user_id": user_id, "mindmap_id": mindmap_id})
        raise HTTPException(
            status_code=e.status_code,
            detail={
                "success": False,
                "error": {
                    "code": e.code.value,
                    "message": e.user_message,
                    "details": e.details,
                },
            },
        )


@router.put("/{mindmap_id}/nodes/{node_id}", response_model=MindMapResponse)
@log_api_call(endpoint="/api/mindmap/{id}/nodes/{node_id}", method="PUT")
async def update_mindmap_node(
    mindmap_id: str,
    node_id: str,
    updates: Dict[str, Any] = Body(...),
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    try:
        mindmap = await get_mindmap_by_id(mindmap_id, user_id, db)

        if "text" in updates and not updates.get("text", "").strip():
            raise create_validation_error(
                message="节点文本不能为空",
                field="text",
                user_message="节点文本不能为空",
            )

        try:
            new_structure = mindmap_service.update_node(
                structure=mindmap.structure,
                node_id=node_id,
                updates=updates,
            )
        except AppError:
            raise
        except Exception as e:
            raise create_validation_error(
                message=f"更新节点失败: {str(e)}",
                field="updates",
                user_message="更新节点失败",
            )

        mindmap.structure = new_structure
        await db.commit()
        await db.refresh(mindmap)

        structured_logger.info(
            event="MINDMAP_UPDATE_NODE",
            message=f"更新节点成功: {mindmap.title}",
            user_id=user_id,
            extra={"mindmap_id": mindmap_id, "node_id": node_id},
        )

        return mindmap

    except AppError as e:
        log_error(e, context={"user_id": user_id, "mindmap_id": mindmap_id, "node_id": node_id})
        raise HTTPException(
            status_code=e.status_code,
            detail={
                "success": False,
                "error": {
                    "code": e.code.value,
                    "message": e.user_message,
                    "details": e.details,
                },
            },
        )


@router.delete("/{mindmap_id}/nodes/{node_id}", response_model=MindMapResponse)
@log_api_call(endpoint="/api/mindmap/{id}/nodes/{node_id}", method="DELETE")
async def delete_mindmap_node(
    mindmap_id: str,
    node_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    try:
        mindmap = await get_mindmap_by_id(mindmap_id, user_id, db)

        try:
            new_structure = mindmap_service.delete_node(
                structure=mindmap.structure,
                node_id=node_id,
            )
        except AppError:
            raise
        except Exception as e:
            raise create_validation_error(
                message=f"删除节点失败: {str(e)}",
                field="node_id",
                user_message="删除节点失败",
            )

        mindmap.structure = new_structure
        await db.commit()
        await db.refresh(mindmap)

        structured_logger.info(
            event="MINDMAP_DELETE_NODE",
            message=f"删除节点成功: {mindmap.title}",
            user_id=user_id,
            extra={"mindmap_id": mindmap_id, "node_id": node_id},
        )

        return mindmap

    except AppError as e:
        log_error(e, context={"user_id": user_id, "mindmap_id": mindmap_id, "node_id": node_id})
        raise HTTPException(
            status_code=e.status_code,
            detail={
                "success": False,
                "error": {
                    "code": e.code.value,
                    "message": e.user_message,
                    "details": e.details,
                },
            },
        )


@router.get("/{mindmap_id}/related-items")
@log_api_call(endpoint="/api/mindmap/{id}/related-items", method="GET")
async def get_mindmap_related_items(
    mindmap_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    try:
        mindmap = await get_mindmap_by_id(mindmap_id, user_id, db)

        all_items_result = await db.execute(
            select(KnowledgeItem)
            .where(KnowledgeItem.user_id == user_id)
            .order_by(desc(KnowledgeItem.updated_at))
            .limit(100)
        )
        all_items = all_items_result.scalars().all()

        related = mindmap_service.get_related_knowledge_items(
            mindmap=mindmap,
            all_items=list(all_items),
        )

        return {
            "mindmap_id": mindmap_id,
            "title": mindmap.title,
            "source_items": related["source_items"],
            "other_items": related["other_items"],
        }

    except AppError as e:
        log_error(e, context={"user_id": user_id, "mindmap_id": mindmap_id})
        raise HTTPException(
            status_code=e.status_code,
            detail={
                "success": False,
                "error": {
                    "code": e.code.value,
                    "message": e.user_message,
                    "details": e.details,
                },
            },
        )


@router.post("/{mindmap_id}/link-items", response_model=MindMapResponse)
@log_api_call(endpoint="/api/mindmap/{id}/link-items", method="POST")
async def link_knowledge_items_to_mindmap(
    mindmap_id: str,
    item_ids: List[str] = Body(..., embed=True),
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    try:
        mindmap = await get_mindmap_by_id(mindmap_id, user_id, db)

        validated_ids = input_validator.validate_ids(
            item_ids,
            field_name="知识项ID列表",
            max_count=MAX_KNOWLEDGE_ITEMS,
        )

        if not validated_ids:
            raise create_validation_error(
                message="没有有效的知识项ID",
                field="item_ids",
                user_message="请选择至少一个有效的知识项",
            )

        result = await db.execute(
            select(KnowledgeItem).where(
                KnowledgeItem.id.in_(validated_ids),
                KnowledgeItem.user_id == user_id,
            )
        )
        items = result.scalars().all()

        if not items:
            raise create_not_found_error(resource_type="知识项")

        current_ids = mindmap.source_knowledge_item_ids or []
        for item in items:
            if item.id not in current_ids:
                current_ids.append(item.id)

        mindmap.source_knowledge_item_ids = current_ids
        await db.commit()
        await db.refresh(mindmap)

        structured_logger.info(
            event="MINDMAP_LINK_ITEMS",
            message=f"关联知识项成功: {mindmap.title}",
            user_id=user_id,
            extra={
                "mindmap_id": mindmap_id,
                "linked_count": len(items),
            },
        )

        return mindmap

    except AppError as e:
        log_error(e, context={"user_id": user_id, "mindmap_id": mindmap_id})
        raise HTTPException(
            status_code=e.status_code,
            detail={
                "success": False,
                "error": {
                    "code": e.code.value,
                    "message": e.user_message,
                    "details": e.details,
                },
            },
        )
