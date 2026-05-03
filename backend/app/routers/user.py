from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import User, CognitiveProfile
from app.schemas import (
    UserResponse,
    CognitiveProfileBase,
    CognitiveProfileResponse,
    LearningStats,
)
from app.services.auth_service import get_current_user_id
from app.services.review_service import review_service
from app.services.llm_service import llm_service

router = APIRouter()


@router.get("/profile", response_model=UserResponse)
async def get_user_profile(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="用户不存在",
        )

    return user


@router.get("/cognitive-profile", response_model=CognitiveProfileResponse)
async def get_cognitive_profile(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(CognitiveProfile).where(CognitiveProfile.user_id == user_id)
    )
    profile = result.scalar_one_or_none()

    if not profile:
        profile = CognitiveProfile(
            user_id=user_id,
            known_topics=[],
            unknown_topics=[],
            topic_proficiency={},
            learning_speed=1.0,
            memory_strength=1.0,
            preferred_learning_styles=[],
        )
        db.add(profile)
        await db.commit()
        await db.refresh(profile)

    return profile


@router.put("/cognitive-profile", response_model=CognitiveProfileResponse)
async def update_cognitive_profile(
    profile_data: CognitiveProfileBase,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(CognitiveProfile).where(CognitiveProfile.user_id == user_id)
    )
    profile = result.scalar_one_or_none()

    if not profile:
        profile = CognitiveProfile(user_id=user_id)
        db.add(profile)

    update_data = profile_data.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(profile, field, value)

    await db.commit()
    await db.refresh(profile)

    return profile


@router.post("/analyze-cognitive-boundary")
async def analyze_cognitive_boundary(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(CognitiveProfile).where(CognitiveProfile.user_id == user_id)
    )
    profile = result.scalar_one_or_none()

    if not profile:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="认知档案不存在",
        )

    known_topics = profile.known_topics or []
    unknown_topics = profile.unknown_topics or []

    from sqlalchemy import select as sa_select, desc
    from app.models import ReviewSession

    reviews_result = await db.execute(
        sa_select(ReviewSession)
        .where(ReviewSession.user_id == user_id)
        .order_by(desc(ReviewSession.created_at))
        .limit(20)
    )
    review_sessions = reviews_result.scalars().all()

    interaction_history = []
    for session in review_sessions:
        interaction_history.append({
            "type": "review",
            "content": f"复习了知识项，结果: {'正确' if session.is_correct else '错误'}",
            "timestamp": session.created_at.isoformat() if session.created_at else None,
        })

    analysis = await llm_service.analyze_cognitive_boundary(
        known_topics=known_topics,
        unknown_topics=unknown_topics,
        interaction_history=interaction_history,
    )

    if analysis.get("topic_proficiency"):
        for topic, proficiency in analysis["topic_proficiency"].items():
            if profile.topic_proficiency is None:
                profile.topic_proficiency = {}
            profile.topic_proficiency[topic] = proficiency

    if analysis.get("learning_speed"):
        profile.learning_speed = analysis["learning_speed"]

    if analysis.get("memory_strength"):
        profile.memory_strength = analysis["memory_strength"]

    if analysis.get("preferred_styles"):
        profile.preferred_learning_styles = analysis["preferred_styles"]

    await db.commit()

    return {
        "analysis": analysis,
        "profile_updated": True,
    }


@router.get("/learning-stats", response_model=LearningStats)
async def get_learning_stats(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    stats = await review_service.get_learning_stats(user_id, db)
    return LearningStats(**stats)
