from datetime import datetime
from typing import Optional, List
from uuid import uuid4
from sqlalchemy import (
    String,
    Text,
    DateTime,
    Integer,
    Float,
    Boolean,
    ForeignKey,
    Index,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB, ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def generate_uuid():
    return str(uuid4())


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=generate_uuid
    )
    username: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    email: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    hashed_password: Mapped[str] = mapped_column(String(255))
    full_name: Mapped[Optional[str]] = mapped_column(String(100))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_superuser: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    cognitive_profile: Mapped[Optional["CognitiveProfile"]] = relationship(
        "CognitiveProfile", back_populates="user", uselist=False
    )
    knowledge_items: Mapped[List["KnowledgeItem"]] = relationship(
        "KnowledgeItem", back_populates="owner"
    )
    review_sessions: Mapped[List["ReviewSession"]] = relationship(
        "ReviewSession", back_populates="user"
    )
    mindmaps: Mapped[List["MindMap"]] = relationship("MindMap", back_populates="user")


class CognitiveProfile(Base):
    __tablename__ = "cognitive_profiles"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=generate_uuid
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), unique=True, index=True
    )
    known_topics: Mapped[Optional[List[str]]] = mapped_column(
        ARRAY(String), default=list
    )
    unknown_topics: Mapped[Optional[List[str]]] = mapped_column(
        ARRAY(String), default=list
    )
    topic_proficiency: Mapped[Optional[dict]] = mapped_column(JSONB, default=dict)
    learning_speed: Mapped[float] = mapped_column(Float, default=1.0)
    memory_strength: Mapped[float] = mapped_column(Float, default=1.0)
    preferred_learning_styles: Mapped[Optional[List[str]]] = mapped_column(
        ARRAY(String), default=list
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    user: Mapped["User"] = relationship("User", back_populates="cognitive_profile")


class KnowledgeItem(Base):
    __tablename__ = "knowledge_items"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=generate_uuid
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), index=True
    )
    title: Mapped[str] = mapped_column(String(255))
    content: Mapped[str] = mapped_column(Text)
    content_type: Mapped[str] = mapped_column(
        String(50), default="text"
    )
    source_url: Mapped[Optional[str]] = mapped_column(String(1000))
    source_type: Mapped[str] = mapped_column(
        String(50), default="manual"
    )
    tags: Mapped[Optional[List[str]]] = mapped_column(ARRAY(String), default=list)
    categories: Mapped[Optional[List[str]]] = mapped_column(
        ARRAY(String), default=list
    )
    key_insights: Mapped[Optional[dict]] = mapped_column(JSONB, default=dict)
    summary: Mapped[Optional[str]] = mapped_column(Text)
    vector_id: Mapped[Optional[str]] = mapped_column(String(100), index=True)
    is_processed: Mapped[bool] = mapped_column(Boolean, default=False)
    processing_status: Mapped[str] = mapped_column(
        String(50), default="pending"
    )
    mastery_level: Mapped[int] = mapped_column(Integer, default=0)
    review_count: Mapped[int] = mapped_column(Integer, default=0)
    last_reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    next_review_at: Mapped[Optional[datetime]] = mapped_column(DateTime, index=True)
    ebbinghaus_stage: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    owner: Mapped["User"] = relationship("User", back_populates="knowledge_items")
    review_sessions: Mapped[List["ReviewSession"]] = relationship(
        "ReviewSession", back_populates="knowledge_item"
    )

    __table_args__ = (
        Index("ix_knowledge_items_tags", "tags", postgresql_using="gin"),
        Index("ix_knowledge_items_categories", "categories", postgresql_using="gin"),
    )


class ReviewSession(Base):
    __tablename__ = "review_sessions"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=generate_uuid
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), index=True
    )
    knowledge_item_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("knowledge_items.id"), index=True
    )
    question: Mapped[str] = mapped_column(Text)
    correct_answer: Mapped[str] = mapped_column(Text)
    user_answer: Mapped[Optional[str]] = mapped_column(Text)
    is_correct: Mapped[Optional[bool]] = mapped_column(Boolean)
    confidence_score: Mapped[Optional[float]] = mapped_column(Float)
    time_spent_seconds: Mapped[Optional[int]] = mapped_column(Integer)
    review_type: Mapped[str] = mapped_column(
        String(50), default="active_recall"
    )
    ebbinghaus_stage_before: Mapped[int] = mapped_column(Integer, default=0)
    ebbinghaus_stage_after: Mapped[Optional[int]] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)

    user: Mapped["User"] = relationship("User", back_populates="review_sessions")
    knowledge_item: Mapped["KnowledgeItem"] = relationship(
        "KnowledgeItem", back_populates="review_sessions"
    )


class MindMap(Base):
    __tablename__ = "mindmaps"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=generate_uuid
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), index=True
    )
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[Optional[str]] = mapped_column(Text)
    structure: Mapped[dict] = mapped_column(JSONB)
    source_knowledge_item_ids: Mapped[Optional[List[str]]] = mapped_column(
        ARRAY(String), default=list
    )
    is_generated: Mapped[bool] = mapped_column(Boolean, default=True)
    generated_from: Mapped[Optional[str]] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    user: Mapped["User"] = relationship("User", back_populates="mindmaps")


class CrawlTask(Base):
    __tablename__ = "crawl_tasks"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=generate_uuid
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), index=True
    )
    url: Mapped[str] = mapped_column(String(1000))
    keywords: Mapped[Optional[List[str]]] = mapped_column(ARRAY(String), default=list)
    max_depth: Mapped[int] = mapped_column(Integer, default=3)
    status: Mapped[str] = mapped_column(
        String(50), default="pending"
    )
    progress: Mapped[int] = mapped_column(Integer, default=0)
    pages_crawled: Mapped[int] = mapped_column(Integer, default=0)
    pages_queued: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[Optional[str]] = mapped_column(Text)
    result_summary: Mapped[Optional[dict]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
