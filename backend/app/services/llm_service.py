from typing import Optional, List, Dict, Any
import openai
from loguru import logger
from tenacity import retry, stop_after_attempt, wait_exponential

from app.config import settings


class LLMService:
    def __init__(self):
        self.client = openai.AsyncOpenAI(
            api_key=settings.OPENAI_API_KEY,
        )
        self.model = settings.OPENAI_MODEL
        self.embedding_model = settings.OPENAI_EMBEDDING_MODEL

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    async def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        json_mode: bool = False,
    ) -> str:
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        try:
            kwargs = {
                "model": self.model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }

            if json_mode:
                kwargs["response_format"] = {"type": "json_object"}

            response = await self.client.chat.completions.create(**kwargs)

            return response.choices[0].message.content.strip()
        except Exception as e:
            logger.error(f"LLM生成失败: {e}")
            raise

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    async def generate_embedding(self, text: str) -> List[float]:
        try:
            text = text.replace("\n", " ")
            response = await self.client.embeddings.create(
                input=[text],
                model=self.embedding_model,
            )
            return response.data[0].embedding
        except Exception as e:
            logger.error(f"生成embedding失败: {e}")
            raise

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    async def generate_embeddings_batch(self, texts: List[str]) -> List[List[float]]:
        try:
            cleaned_texts = [text.replace("\n", " ") for text in texts]
            response = await self.client.embeddings.create(
                input=cleaned_texts,
                model=self.embedding_model,
            )
            embeddings = [data.embedding for data in response.data]
            return embeddings
        except Exception as e:
            logger.error(f"批量生成embedding失败: {e}")
            raise

    async def summarize_text(self, text: str, max_length: int = 200) -> str:
        system_prompt = (
            "你是一位专业的内容摘要专家。请根据用户提供的内容，生成简洁、准确的摘要。"
            f"摘要长度控制在{max_length}字左右。请直接输出摘要内容。"
        )

        prompt = f"请为以下内容生成摘要：\n\n{text}"

        return await self.generate(
            prompt=prompt,
            system_prompt=system_prompt,
            temperature=0.3,
            max_tokens=max_length,
        )

    async def extract_key_insights(self, text: str) -> Dict[str, Any]:
        system_prompt = (
            "你是一位知识提取专家。请从用户提供的内容中提取关键见解(insights)。"
            "请以JSON格式输出，包含以下字段："
            '{"insights": [{"title": "见解标题", "description": "详细描述", "importance": 0.8}], '
            '"main_topics": ["主题1", "主题2"], "key_terms": ["术语1", "术语2"]}'
        )

        prompt = f"请从以下内容中提取关键见解：\n\n{text}"

        result = await self.generate(
            prompt=prompt,
            system_prompt=system_prompt,
            temperature=0.3,
            max_tokens=2000,
            json_mode=True,
        )

        import json

        try:
            return json.loads(result)
        except json.JSONDecodeError:
            logger.warning(f"解析key insights JSON失败: {result}")
            return {"insights": [], "main_topics": [], "key_terms": []}

    async def generate_review_question(self, content: str, title: str) -> Dict[str, str]:
        system_prompt = (
            "你是一位教育专家。请为以下学习内容生成一个用于主动回忆的测试问题和标准答案。"
            "问题应该测试对核心概念的理解，而不仅仅是事实记忆。"
            "请以JSON格式输出：{'question': '问题内容', 'correct_answer': '标准答案', 'hint': '提示'}"
        )

        prompt = f"标题: {title}\n\n内容: {content}\n\n请为这段内容生成一个主动回忆测试问题。"

        result = await self.generate(
            prompt=prompt,
            system_prompt=system_prompt,
            temperature=0.7,
            max_tokens=1000,
            json_mode=True,
        )

        import json

        try:
            return json.loads(result)
        except json.JSONDecodeError:
            logger.warning(f"解析review question JSON失败: {result}")
            return {
                "question": f"请回忆并解释：{title}",
                "correct_answer": content[:500],
                "hint": "请回忆这段内容的主要要点",
            }

    async def evaluate_answer(
        self,
        question: str,
        correct_answer: str,
        user_answer: str,
    ) -> Dict[str, Any]:
        system_prompt = (
            "你是一位公正的教育评估专家。请评估用户的答案与标准答案的相似度和正确性。"
            "请以JSON格式输出：{"
            '"is_correct": true/false, '
            '"correctness_score": 0.0-1.0, '
            '"feedback": "详细的反馈意见，指出优点和需要改进的地方", '
            '"key_points_missed": ["遗漏的关键点"], '
            '"explanation": "为什么这样评估"}'
        )

        prompt = f"""
问题: {question}

标准答案: {correct_answer}

用户答案: {user_answer}

请评估用户答案的正确性。
"""

        result = await self.generate(
            prompt=prompt,
            system_prompt=system_prompt,
            temperature=0.3,
            max_tokens=1500,
            json_mode=True,
        )

        import json

        try:
            return json.loads(result)
        except json.JSONDecodeError:
            logger.warning(f"解析evaluate answer JSON失败: {result}")
            return {
                "is_correct": False,
                "correctness_score": 0.0,
                "feedback": "答案需要更多细节",
                "key_points_missed": [],
                "explanation": "无法详细评估",
            }

    async def generate_mindmap_structure(
        self,
        title: str,
        contents: List[str],
        keywords: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        system_prompt = (
            "你是一位思维导图专家。请根据提供的内容生成一个层次清晰的思维导图结构。"
            "请以JSON格式输出，结构如下："
            '{"root": {"id": "root", "text": "主题", "children": [{"id": "node1", "text": "子主题", "children": [...]}]}}'
            "每个节点可以有children和metadata字段。请确保结构合理、层次分明。"
        )

        contents_str = "\n\n".join([f"内容{i+1}:\n{content}" for i, content in enumerate(contents)])
        keywords_str = f"\n关键词: {', '.join(keywords)}" if keywords else ""

        prompt = f"思维导图主题: {title}\n\n{contents_str}{keywords_str}\n\n请为以上内容生成思维导图结构。"

        result = await self.generate(
            prompt=prompt,
            system_prompt=system_prompt,
            temperature=0.5,
            max_tokens=3000,
            json_mode=True,
        )

        import json

        try:
            return json.loads(result)
        except json.JSONDecodeError:
            logger.warning(f"解析mindmap JSON失败: {result}")
            return {
                "root": {
                    "id": "root",
                    "text": title,
                    "children": [
                        {"id": "node1", "text": "主要内容", "children": []}
                    ],
                }
            }

    async def analyze_cognitive_boundary(
        self,
        known_topics: List[str],
        unknown_topics: List[str],
        interaction_history: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        system_prompt = (
            "你是一位认知科学专家。请根据用户的已知主题、未知主题和交互历史，"
            "分析用户的认知边界和学习偏好。"
            "请以JSON格式输出：{"
            '"topic_proficiency": {"主题1": 0.8, "主题2": 0.3}, '
            '"learning_speed": 0.85, '
            '"memory_strength": 0.75, '
            '"preferred_styles": ["视觉学习", "主动实践"], '
            '"recommendations": ["建议学习的主题1", "建议学习的主题2"], '
            '"knowledge_gaps": ["知识缺口1", "知识缺口2"]}'
        )

        history_str = "\n".join(
            [f"- {h.get('type', 'interaction')}: {h.get('content', '')[:100]}" for h in interaction_history[:20]]
        )

        prompt = f"""
已知主题: {', '.join(known_topics) if known_topics else '无'}
未知主题: {', '.join(unknown_topics) if unknown_topics else '无'}

最近交互历史:
{history_str}

请分析用户的认知边界和学习偏好。
"""

        result = await self.generate(
            prompt=prompt,
            system_prompt=system_prompt,
            temperature=0.5,
            max_tokens=2000,
            json_mode=True,
        )

        import json

        try:
            return json.loads(result)
        except json.JSONDecodeError:
            logger.warning(f"解析cognitive boundary JSON失败: {result}")
            return {
                "topic_proficiency": {},
                "learning_speed": 1.0,
                "memory_strength": 1.0,
                "preferred_styles": [],
                "recommendations": [],
                "knowledge_gaps": [],
            }


llm_service = LLMService()
