from typing import List, Dict, Any, Optional
import chromadb
from chromadb.config import Settings as ChromaSettings
from loguru import logger

from app.config import settings
from app.services.llm_service import llm_service


class VectorStoreService:
    def __init__(self):
        self.persist_directory = settings.CHROMA_PERSIST_DIRECTORY
        self.client = chromadb.PersistentClient(
            path=self.persist_directory,
            settings=ChromaSettings(
                is_persistent=True,
                allow_reset=True,
            ),
        )
        self.collections = {}

    def _get_or_create_collection(self, user_id: str):
        collection_name = f"user_{user_id}"
        if collection_name not in self.collections:
            try:
                self.collections[collection_name] = self.client.get_collection(
                    name=collection_name
                )
            except Exception:
                self.collections[collection_name] = self.client.create_collection(
                    name=collection_name,
                    metadata={"user_id": user_id},
                )
        return self.collections[collection_name]

    async def add_knowledge_item(
        self,
        user_id: str,
        item_id: str,
        title: str,
        content: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> str:
        collection = self._get_or_create_collection(user_id)

        full_text = f"标题: {title}\n\n内容: {content}"
        embedding = await llm_service.generate_embedding(full_text)

        final_metadata = {
            "item_id": item_id,
            "title": title,
            "content_length": len(content),
        }
        if metadata:
            final_metadata.update(metadata)

        collection.add(
            ids=[item_id],
            embeddings=[embedding],
            documents=[full_text],
            metadatas=[final_metadata],
        )

        logger.info(f"已向向量库添加知识项: {item_id} (用户: {user_id})")
        return item_id

    async def batch_add_knowledge_items(
        self,
        user_id: str,
        items: List[Dict[str, Any]],
    ) -> List[str]:
        if not items:
            return []

        collection = self._get_or_create_collection(user_id)

        ids = []
        embeddings = []
        documents = []
        metadatas = []

        texts_to_embed = []
        for item in items:
            full_text = f"标题: {item['title']}\n\n内容: {item['content']}"
            texts_to_embed.append(full_text)

            ids.append(item["id"])
            documents.append(full_text)

            metadata = {
                "item_id": item["id"],
                "title": item["title"],
                "content_length": len(item["content"]),
            }
            if item.get("metadata"):
                metadata.update(item["metadata"])
            metadatas.append(metadata)

        embeddings = await llm_service.generate_embeddings_batch(texts_to_embed)

        collection.add(
            ids=ids,
            embeddings=embeddings,
            documents=documents,
            metadatas=metadatas,
        )

        logger.info(f"已批量向向量库添加 {len(items)} 个知识项 (用户: {user_id})")
        return ids

    async def search(
        self,
        user_id: str,
        query: str,
        top_k: int = 5,
        filter_metadata: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        collection = self._get_or_create_collection(user_id)

        query_embedding = await llm_service.generate_embedding(query)

        search_kwargs = {
            "query_embeddings": [query_embedding],
            "n_results": top_k,
            "include": ["documents", "metadatas", "distances"],
        }

        if filter_metadata:
            search_kwargs["where"] = filter_metadata

        results = collection.query(**search_kwargs)

        formatted_results = []
        for i, distance in enumerate(results["distances"][0]):
            metadata = results["metadatas"][0][i]
            document = results["documents"][0][i]

            similarity_score = 1.0 - (distance / 2.0)

            formatted_results.append({
                "id": metadata.get("item_id", results["ids"][0][i]),
                "title": metadata.get("title", ""),
                "content": document,
                "similarity_score": similarity_score,
                "distance": distance,
                "metadata": metadata,
            })

        return formatted_results

    async def bidirectional_search(
        self,
        user_id: str,
        query: str,
        top_k: int = 5,
    ) -> Dict[str, Any]:
        forward_results = await self.search(
            user_id=user_id,
            query=query,
            top_k=top_k,
        )

        if not forward_results:
            return {
                "query": query,
                "forward_results": [],
                "backward_results": [],
                "connected_results": [],
            }

        backward_queries = []
        for result in forward_results[:3]:
            title = result.get("title", "")
            content = result.get("content", "")[:200]
            backward_queries.append(f"{title}: {content}")

        backward_results = []
        for bq in backward_queries:
            b_results = await self.search(
                user_id=user_id,
                query=bq,
                top_k=top_k,
            )
            backward_results.extend(b_results)

        seen_ids = set()
        unique_backward = []
        for r in backward_results:
            if r["id"] not in seen_ids:
                seen_ids.add(r["id"])
                unique_backward.append(r)

        connected_ids = set(r["id"] for r in forward_results)
        connected_results = []
        for r in unique_backward:
            if r["id"] not in connected_ids:
                connected_results.append(r)

        return {
            "query": query,
            "forward_results": forward_results,
            "backward_results": unique_backward,
            "connected_results": connected_results,
        }

    async def delete_knowledge_item(self, user_id: str, item_id: str) -> bool:
        try:
            collection = self._get_or_create_collection(user_id)
            collection.delete(ids=[item_id])
            logger.info(f"已从向量库删除知识项: {item_id} (用户: {user_id})")
            return True
        except Exception as e:
            logger.error(f"删除向量库知识项失败: {e}")
            return False

    async def update_knowledge_item(
        self,
        user_id: str,
        item_id: str,
        title: str,
        content: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> str:
        await self.delete_knowledge_item(user_id, item_id)
        return await self.add_knowledge_item(
            user_id=user_id,
            item_id=item_id,
            title=title,
            content=content,
            metadata=metadata,
        )

    async def get_collection_stats(self, user_id: str) -> Dict[str, Any]:
        try:
            collection = self._get_or_create_collection(user_id)
            count = collection.count()
            return {
                "user_id": user_id,
                "total_items": count,
            }
        except Exception as e:
            logger.error(f"获取集合统计失败: {e}")
            return {
                "user_id": user_id,
                "total_items": 0,
                "error": str(e),
            }


vector_store_service = VectorStoreService()
