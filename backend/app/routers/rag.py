from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import KnowledgeItem
from app.schemas import (
    RAGQuery,
    RAGResponse,
    RAGResult,
)
from app.services.auth_service import get_current_user_id
from app.services.vector_store_service import vector_store_service
from app.services.llm_service import llm_service

router = APIRouter()


@router.post("/search", response_model=RAGResponse)
async def rag_search(
    query_data: RAGQuery,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    results = await vector_store_service.search(
        user_id=user_id,
        query=query_data.query,
        top_k=query_data.top_k,
    )

    if not results:
        return RAGResponse(
            query=query_data.query,
            results=[],
            total_count=0,
            generated_answer=None,
        )

    rag_results = []
    context_parts = []

    for result in results:
        metadata = result.get("metadata", {})
        rag_result = RAGResult(
            id=result["id"],
            title=result["title"],
            content=result["content"] if query_data.include_content else result["content"][:200],
            similarity_score=result["similarity_score"],
            rerank_score=None,
            source_url=metadata.get("source_url"),
            tags=metadata.get("tags", []),
        )
        rag_results.append(rag_result)

        if query_data.include_content:
            context_parts.append(
                f"标题: {result['title']}\n内容: {result['content'][:500]}\n---"
            )

    generated_answer = None
    if context_parts:
        try:
            system_prompt = (
                "你是一位知识助手。请根据用户提供的上下文信息，回答用户的问题。"
                "如果上下文中没有足够的信息来回答问题，请诚实地说明。"
                "回答应该简洁、准确、有帮助。"
            )

            context_str = "\n\n".join(context_parts)
            prompt = (
                f"用户问题: {query_data.query}\n\n"
                f"相关上下文:\n{context_str}\n\n"
                f"请根据以上上下文回答用户的问题。"
            )

            generated_answer = await llm_service.generate(
                prompt=prompt,
                system_prompt=system_prompt,
                temperature=0.3,
                max_tokens=1000,
            )
        except Exception as e:
            import logging
            logging.error(f"生成RAG回答失败: {e}")

    return RAGResponse(
        query=query_data.query,
        results=rag_results,
        total_count=len(rag_results),
        generated_answer=generated_answer,
    )


@router.post("/bidirectional-search")
async def rag_bidirectional_search(
    query_data: RAGQuery,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    results = await vector_store_service.bidirectional_search(
        user_id=user_id,
        query=query_data.query,
        top_k=query_data.top_k,
    )

    forward_results = []
    for result in results.get("forward_results", []):
        metadata = result.get("metadata", {})
        forward_results.append({
            "id": result["id"],
            "title": result["title"],
            "content": result["content"][:300],
            "similarity_score": result["similarity_score"],
            "tags": metadata.get("tags", []),
        })

    connected_results = []
    for result in results.get("connected_results", []):
        metadata = result.get("metadata", {})
        connected_results.append({
            "id": result["id"],
            "title": result["title"],
            "content": result["content"][:300],
            "similarity_score": result["similarity_score"],
            "tags": metadata.get("tags", []),
        })

    return {
        "query": results["query"],
        "forward_search": {
            "count": len(forward_results),
            "results": forward_results,
        },
        "connected_knowledge": {
            "count": len(connected_results),
            "results": connected_results,
        },
    }


@router.post("/chat")
async def rag_chat(
    query: str,
    conversation_history: Optional[List[dict]] = None,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    search_results = await vector_store_service.search(
        user_id=user_id,
        query=query,
        top_k=5,
    )

    context_parts = []
    for result in search_results:
        context_parts.append(
            f"文档标题: {result['title']}\n内容: {result['content'][:600]}\n---"
        )

    try:
        system_prompt = (
            "你是一位专业的知识助手，基于用户的私有知识库进行回答。"
            "请仔细阅读提供的上下文信息，并用这些信息来回答用户的问题。"
            "如果上下文中没有足够的信息，请诚实地说明你不知道答案，不要编造。"
            "回答应该清晰、有帮助，并引用相关的文档来源。"
        )

        messages = [{"role": "system", "content": system_prompt}]

        if conversation_history:
            for msg in conversation_history[-10:]:
                if msg.get("role") in ["user", "assistant"]:
                    messages.append({
                        "role": msg["role"],
                        "content": msg.get("content", ""),
                    })

        context_str = "\n\n".join(context_parts) if context_parts else "没有找到相关的文档。"
        user_msg = (
            f"当前问题: {query}\n\n"
            f"相关知识库内容:\n{context_str}\n\n"
            f"请根据以上信息回答问题。"
        )
        messages.append({"role": "user", "content": user_msg})

        import openai
        from app.config import settings

        client = openai.AsyncOpenAI(api_key=settings.OPENAI_API_KEY)

        response = await client.chat.completions.create(
            model=settings.OPENAI_MODEL,
            messages=messages,
            temperature=0.7,
            max_tokens=1500,
        )

        answer = response.choices[0].message.content.strip()

        cited_sources = []
        for result in search_results[:3]:
            if result["similarity_score"] > 0.7:
                cited_sources.append({
                    "id": result["id"],
                    "title": result["title"],
                    "relevance_score": result["similarity_score"],
                })

        return {
            "answer": answer,
            "cited_sources": cited_sources,
            "total_sources_found": len(search_results),
        }

    except Exception as e:
        import logging
        logging.error(f"RAG聊天失败: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"生成回答失败: {str(e)}",
        )


@router.get("/collection-stats")
async def get_collection_stats(
    user_id: str = Depends(get_current_user_id),
):
    stats = await vector_store_service.get_collection_stats(user_id)
    return stats
