from typing import List, Optional
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, desc, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import KnowledgeItem, ReviewSession, CognitiveProfile
from app.schemas import (
    ReviewQuestion,
    ReviewSessionCreate,
    ReviewAnswer,
    ReviewResult,
)
from app.services.auth_service import get_current_user_id
from app.services.review_service import review_service
from app.services.llm_service import llm_service

router = APIRouter()


@router.get("/due", response_model=List[ReviewQuestion])
async def get_due_reviews(
    limit: int = 10,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    now = datetime.utcnow()

    result = await db.execute(
        select(KnowledgeItem)
        .where(
            KnowledgeItem.user_id == user_id,
            KnowledgeItem.next_review_at <= now,
            KnowledgeItem.is_processed == True,
        )
        .order_by(KnowledgeItem.next_review_at.asc())
        .limit(limit)
    )
    due_items = result.scalars().all()

    if not due_items:
        return []

    questions = await review_service.generate_review_questions(due_items, count=len(due_items))

    return [ReviewQuestion(**q) for q in questions]


@router.post("/start")
async def start_review_session(
    session_data: ReviewSessionCreate,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    item_result = await db.execute(
        select(KnowledgeItem).where(
            KnowledgeItem.id == session_data.knowledge_item_id,
            KnowledgeItem.user_id == user_id,
        )
    )
    item = item_result.scalar_one_or_none()

    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="知识项不存在",
        )

    question_data = await llm_service.generate_review_question(
        content=item.content,
        title=item.title,
    )

    session = ReviewSession(
        user_id=user_id,
        knowledge_item_id=item.id,
        question=question_data.get("question", ""),
        correct_answer=question_data.get("correct_answer", ""),
        review_type=session_data.review_type.value,
        ebbinghaus_stage_before=item.ebbinghaus_stage,
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)

    return {
        "session_id": session.id,
        "question": session.question,
        "hint": question_data.get("hint"),
        "knowledge_item_id": item.id,
        "knowledge_item_title": item.title,
    }


@router.post("/submit", response_model=ReviewResult)
async def submit_review_answer(
    answer_data: ReviewAnswer,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    session_result = await db.execute(
        select(ReviewSession).where(
            ReviewSession.id == answer_data.session_id,
            ReviewSession.user_id == user_id,
            ReviewSession.completed_at.is_(None),
        )
    )
    session = session_result.scalar_one_or_none()

    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="复习会话不存在或已完成",
        )

    item_result = await db.execute(
        select(KnowledgeItem).where(KnowledgeItem.id == session.knowledge_item_id)
    )
    item = item_result.scalar_one_or_none()

    evaluation = await review_service.evaluate_review_answer(
        question=session.question,
        correct_answer=session.correct_answer,
        user_answer=answer_data.user_answer,
    )

    is_correct = evaluation.get("is_correct", False)
    correctness_score = evaluation.get("correctness_score", 0.0)

    review_update = review_service.calculate_next_review(
        current_stage=session.ebbinghaus_stage_before,
        is_correct=is_correct,
        correctness_score=correctness_score,
    )

    new_stage = review_update["new_stage"]
    next_review_at = review_update["next_review_at"]

    session.user_answer = answer_data.user_answer
    session.is_correct = is_correct
    session.confidence_score = answer_data.confidence_score
    session.time_spent_seconds = answer_data.time_spent_seconds
    session.ebbinghaus_stage_after = new_stage
    session.completed_at = datetime.utcnow()

    if item:
        item.ebbinghaus_stage = new_stage
        item.next_review_at = next_review_at
        item.last_reviewed_at = datetime.utcnow()
        item.review_count += 1

        review_count_result = await db.execute(
            select(ReviewSession).where(
                ReviewSession.knowledge_item_id == item.id,
                ReviewSession.completed_at.isnot(None),
            )
        )
        all_reviews = review_count_result.scalars().all()
        item.mastery_level = review_service.calculate_mastery_level(list(all_reviews))

        profile_result = await db.execute(
            select(CognitiveProfile).where(CognitiveProfile.user_id == user_id)
        )
        profile = profile_result.scalar_one_or_none()
        if profile:
            await review_service.update_cognitive_profile(
                profile=profile,
                knowledge_item=item,
                is_correct=is_correct,
                correctness_score=correctness_score,
            )

    await db.commit()

    return ReviewResult(
        session_id=session.id,
        is_correct=is_correct,
        correctness_score=correctness_score,
        feedback=evaluation.get("feedback", ""),
        next_review_at=next_review_at,
        new_ebbinghaus_stage=new_stage,
    )


@router.get("/history")
async def get_review_history(
    skip: int = 0,
    limit: int = 20,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(ReviewSession)
        .where(
            ReviewSession.user_id == user_id,
            ReviewSession.completed_at.isnot(None),
        )
        .order_by(desc(ReviewSession.completed_at))
        .offset(skip)
        .limit(limit)
    )
    sessions = result.scalars().all()

    history = []
    for session in sessions:
        history.append({
            "session_id": session.id,
            "knowledge_item_id": session.knowledge_item_id,
            "question": session.question,
            "is_correct": session.is_correct,
            "correctness_score": (
                session.confidence_score if session.confidence_score is not None
                else (1.0 if session.is_correct else 0.0)
            ),
            "review_type": session.review_type,
            "ebbinghaus_stage_before": session.ebbinghaus_stage_before,
            "ebbinghaus_stage_after": session.ebbinghaus_stage_after,
            "created_at": session.created_at,
            "completed_at": session.completed_at,
        })

    return {
        "total": len(history),
        "items": history,
    }


@router.get("/stats")
async def get_review_stats(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    now = datetime.utcnow()

    pending_result = await db.execute(
        select(KnowledgeItem).where(
            KnowledgeItem.user_id == user_id,
            KnowledgeItem.next_review_at <= now,
        )
    )
    pending_count = len(pending_result.scalars().all())

    total_result = await db.execute(
        select(KnowledgeItem).where(KnowledgeItem.user_id == user_id)
    )
    total_items = len(total_result.scalars().all())

    mastered_result = await db.execute(
        select(KnowledgeItem).where(
            KnowledgeItem.user_id == user_id,
            KnowledgeItem.mastery_level >= 4,
        )
    )
    mastered_count = len(mastered_result.scalars().all())

    sessions_result = await db.execute(
        select(ReviewSession).where(
            ReviewSession.user_id == user_id,
            ReviewSession.completed_at.isnot(None),
        )
    )
    all_sessions = sessions_result.scalars().all()
    total_sessions = len(all_sessions)

    correct_count = sum(1 for s in all_sessions if s.is_correct)
    accuracy = correct_count / total_sessions if total_sessions > 0 else 0.0

    stage_distribution = {}
    items_result = await db.execute(
        select(KnowledgeItem).where(KnowledgeItem.user_id == user_id)
    )
    items = items_result.scalars().all()
    for item in items:
        stage = item.ebbinghaus_stage
        stage_distribution[stage] = stage_distribution.get(stage, 0) + 1

    return {
        "total_knowledge_items": total_items,
        "mastered_items": mastered_count,
        "pending_reviews": pending_count,
        "total_review_sessions": total_sessions,
        "overall_accuracy": round(accuracy, 2),
        "ebbinghaus_stage_distribution": stage_distribution,
    }
