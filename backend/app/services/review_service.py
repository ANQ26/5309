from typing import List, Dict, Any, Optional
from datetime import datetime, timedelta
from loguru import logger

from app.config import settings
from app.models import KnowledgeItem, ReviewSession, CognitiveProfile
from app.services.llm_service import llm_service


class ReviewService:
    def __init__(self):
        self.ebbinghaus_intervals = settings.EBBINGHAUS_INTERVALS

    def calculate_next_review(
        self,
        current_stage: int,
        is_correct: bool,
        correctness_score: float,
    ) -> Dict[str, Any]:
        intervals = self.ebbinghaus_intervals

        if is_correct and correctness_score >= 0.7:
            new_stage = min(current_stage + 1, len(intervals) - 1)
        elif correctness_score >= 0.4:
            new_stage = max(0, current_stage - 1)
        else:
            new_stage = 0

        if new_stage < len(intervals):
            hours_to_add = intervals[new_stage]
        else:
            hours_to_add = intervals[-1] * 2

        next_review_at = datetime.utcnow() + timedelta(hours=hours_to_add)

        return {
            "new_stage": new_stage,
            "next_review_at": next_review_at,
            "hours_interval": hours_to_add,
        }

    async def generate_review_questions(
        self,
        knowledge_items: List[KnowledgeItem],
        count: int = 5,
    ) -> List[Dict[str, Any]]:
        if not knowledge_items:
            return []

        questions = []
        for item in knowledge_items[:count]:
            try:
                question_data = await llm_service.generate_review_question(
                    content=item.content,
                    title=item.title,
                )
                questions.append({
                    "knowledge_item_id": item.id,
                    "knowledge_item_title": item.title,
                    "question": question_data.get("question", ""),
                    "correct_answer": question_data.get("correct_answer", ""),
                    "hint": question_data.get("hint", ""),
                })
            except Exception as e:
                logger.error(f"生成复习问题失败 (ID: {item.id}): {e}")
                questions.append({
                    "knowledge_item_id": item.id,
                    "knowledge_item_title": item.title,
                    "question": f"请回忆并解释：{item.title}",
                    "correct_answer": item.content[:500],
                    "hint": "请回忆这段内容的主要要点",
                })

        return questions

    async def evaluate_review_answer(
        self,
        question: str,
        correct_answer: str,
        user_answer: str,
    ) -> Dict[str, Any]:
        try:
            evaluation = await llm_service.evaluate_answer(
                question=question,
                correct_answer=correct_answer,
                user_answer=user_answer,
            )
            return evaluation
        except Exception as e:
            logger.error(f"评估答案失败: {e}")
            from difflib import SequenceMatcher

            similarity = SequenceMatcher(None, user_answer.lower(), correct_answer.lower()).ratio()

            return {
                "is_correct": similarity >= 0.5,
                "correctness_score": similarity,
                "feedback": "答案与标准答案的相似度为 {:.1%}".format(similarity),
                "key_points_missed": [],
                "explanation": "基于文本相似度的简单评估",
            }

    async def update_cognitive_profile(
        self,
        profile: CognitiveProfile,
        knowledge_item: KnowledgeItem,
        is_correct: bool,
        correctness_score: float,
    ) -> CognitiveProfile:
        if profile.topic_proficiency is None:
            profile.topic_proficiency = {}

        topics = knowledge_item.tags or []
        for category in knowledge_item.categories or []:
            if category not in topics:
                topics.append(category)

        for topic in topics:
            current = profile.topic_proficiency.get(topic, 0.5)
            if is_correct:
                new_score = min(1.0, current + 0.05 * correctness_score)
            else:
                new_score = max(0.0, current - 0.1 * (1 - correctness_score))
            profile.topic_proficiency[topic] = round(new_score, 3)

        if is_correct and correctness_score >= 0.8:
            profile.memory_strength = min(2.0, profile.memory_strength + 0.02)
        elif correctness_score < 0.5:
            profile.memory_strength = max(0.1, profile.memory_strength - 0.03)

        return profile

    def get_items_due_for_review(
        self,
        knowledge_items: List[KnowledgeItem],
        limit: int = 10,
    ) -> List[KnowledgeItem]:
        now = datetime.utcnow()

        due_items = [
            item for item in knowledge_items
            if item.next_review_at and item.next_review_at <= now
        ]

        due_items.sort(key=lambda x: (
            x.next_review_at if x.next_review_at else datetime.min,
            -x.ebbinghaus_stage,
        ))

        return due_items[:limit]

    def calculate_mastery_level(
        self,
        review_sessions: List[ReviewSession],
    ) -> int:
        if not review_sessions:
            return 0

        correct_count = sum(1 for s in review_sessions if s.is_correct)
        total_count = len(review_sessions)

        accuracy = correct_count / total_count if total_count > 0 else 0

        recent_sessions = sorted(
            review_sessions,
            key=lambda s: s.created_at,
            reverse=True
        )[:5]

        recent_correct = sum(1 for s in recent_sessions if s.is_correct)
        recent_accuracy = recent_correct / len(recent_sessions) if recent_sessions else 0

        final_score = accuracy * 0.6 + recent_accuracy * 0.4

        if final_score >= 0.9:
            return 5
        elif final_score >= 0.75:
            return 4
        elif final_score >= 0.5:
            return 3
        elif final_score >= 0.25:
            return 2
        else:
            return 1

    async def get_learning_stats(
        self,
        user_id: str,
        db,
    ) -> Dict[str, Any]:
        from sqlalchemy import select, func
        from sqlalchemy.ext.asyncio import AsyncSession

        session: AsyncSession = db

        total_result = await session.execute(
            select(func.count(KnowledgeItem.id)).where(
                KnowledgeItem.user_id == user_id
            )
        )
        total_items = total_result.scalar() or 0

        mastered_result = await session.execute(
            select(func.count(KnowledgeItem.id)).where(
                KnowledgeItem.user_id == user_id,
                KnowledgeItem.mastery_level >= 4,
            )
        )
        mastered_items = mastered_result.scalar() or 0

        in_progress_result = await session.execute(
            select(func.count(KnowledgeItem.id)).where(
                KnowledgeItem.user_id == user_id,
                KnowledgeItem.mastery_level > 0,
                KnowledgeItem.mastery_level < 4,
            )
        )
        in_progress_items = in_progress_result.scalar() or 0

        now = datetime.utcnow()
        pending_result = await session.execute(
            select(func.count(KnowledgeItem.id)).where(
                KnowledgeItem.user_id == user_id,
                KnowledgeItem.next_review_at <= now,
            )
        )
        pending_review = pending_result.scalar() or 0

        total_reviews_result = await session.execute(
            select(func.count(ReviewSession.id)).where(
                ReviewSession.user_id == user_id,
                ReviewSession.completed_at.isnot(None),
            )
        )
        total_reviews = total_reviews_result.scalar() or 0

        correct_reviews_result = await session.execute(
            select(func.count(ReviewSession.id)).where(
                ReviewSession.user_id == user_id,
                ReviewSession.completed_at.isnot(None),
                ReviewSession.is_correct == True,
            )
        )
        correct_reviews = correct_reviews_result.scalar() or 0

        average_accuracy = correct_reviews / total_reviews if total_reviews > 0 else 0.0

        return {
            "total_knowledge_items": total_items,
            "mastered_items": mastered_items,
            "in_progress_items": in_progress_items,
            "pending_review_count": pending_review,
            "total_review_sessions": total_reviews,
            "average_accuracy": round(average_accuracy, 2),
            "review_streak_days": 0,
        }


review_service = ReviewService()
