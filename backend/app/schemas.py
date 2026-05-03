from datetime import datetime
from typing import Optional, List, Any, Dict
from pydantic import BaseModel, Field
from enum import Enum


class UserRole(str, Enum):
    USER = "user"
    ADMIN = "admin"


class ContentType(str, Enum):
    TEXT = "text"
    ARTICLE = "article"
    PDF = "pdf"
    DOCX = "docx"
    IMAGE = "image"
    AUDIO = "audio"
    VIDEO = "video"


class SourceType(str, Enum):
    MANUAL = "manual"
    WEBSITE = "website"
    SEARCH_ENGINE = "search_engine"
    SOCIAL_MEDIA = "social_media"
    FILE_UPLOAD = "file_upload"


class TaskStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ReviewType(str, Enum):
    ACTIVE_RECALL = "active_recall"
    SPACED_REPETITION = "spaced_repetition"
    QUIZ = "quiz"


class UserBase(BaseModel):
    username: str = Field(..., min_length=3, max_length=50)
    email: str = Field(..., pattern=r"^[\w\.-]+@[\w\.-]+\.\w+$")
    full_name: Optional[str] = Field(None, max_length=100)


class UserCreate(UserBase):
    password: str = Field(..., min_length=8)


class UserLogin(BaseModel):
    username: str
    password: str


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class TokenData(BaseModel):
    user_id: Optional[str] = None
    username: Optional[str] = None


class UserResponse(UserBase):
    id: str
    is_active: bool
    is_superuser: bool
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class CognitiveProfileBase(BaseModel):
    known_topics: Optional[List[str]] = []
    unknown_topics: Optional[List[str]] = []
    topic_proficiency: Optional[Dict[str, float]] = {}
    learning_speed: float = 1.0
    memory_strength: float = 1.0
    preferred_learning_styles: Optional[List[str]] = []


class CognitiveProfileResponse(CognitiveProfileBase):
    id: str
    user_id: str
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class KnowledgeItemBase(BaseModel):
    title: str = Field(..., max_length=255)
    content: str
    content_type: ContentType = ContentType.TEXT
    source_url: Optional[str] = Field(None, max_length=1000)
    source_type: SourceType = SourceType.MANUAL
    tags: Optional[List[str]] = []
    categories: Optional[List[str]] = []


class KnowledgeItemCreate(KnowledgeItemBase):
    pass


class KnowledgeItemUpdate(BaseModel):
    title: Optional[str] = Field(None, max_length=255)
    content: Optional[str] = None
    tags: Optional[List[str]] = None
    categories: Optional[List[str]] = None


class KeyInsight(BaseModel):
    title: str
    description: str
    importance: float = Field(default=1.0, ge=0, le=1)


class MindMapNode(BaseModel):
    id: str
    text: str
    children: Optional[List["MindMapNode"]] = []
    metadata: Optional[Dict[str, Any]] = {}


class KnowledgeItemResponse(KnowledgeItemBase):
    id: str
    user_id: str
    summary: Optional[str] = None
    key_insights: Optional[Dict[str, Any]] = {}
    is_processed: bool
    processing_status: TaskStatus
    mastery_level: int
    review_count: int
    last_reviewed_at: Optional[datetime]
    next_review_at: Optional[datetime]
    ebbinghaus_stage: int
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class ReviewQuestion(BaseModel):
    id: str
    question: str
    correct_answer: str
    hint: Optional[str] = None
    knowledge_item_id: str
    knowledge_item_title: str


class ReviewSessionCreate(BaseModel):
    knowledge_item_id: str
    review_type: ReviewType = ReviewType.ACTIVE_RECALL


class ReviewAnswer(BaseModel):
    session_id: str
    user_answer: str
    confidence_score: Optional[float] = Field(None, ge=0, le=1)
    time_spent_seconds: Optional[int] = None


class ReviewResult(BaseModel):
    session_id: str
    is_correct: bool
    correctness_score: float
    feedback: str
    next_review_at: Optional[datetime]
    new_ebbinghaus_stage: int


class CrawlTaskCreate(BaseModel):
    url: str = Field(..., max_length=1000)
    keywords: Optional[List[str]] = []
    max_depth: int = Field(default=3, ge=1, le=10)


class CrawlTaskResponse(BaseModel):
    id: str
    user_id: str
    url: str
    keywords: Optional[List[str]] = []
    max_depth: int
    status: TaskStatus
    progress: int
    pages_crawled: int
    pages_queued: int
    error_message: Optional[str] = None
    result_summary: Optional[Dict[str, Any]] = {}
    created_at: datetime
    started_at: Optional[datetime]
    completed_at: Optional[datetime]

    class Config:
        from_attributes = True


class RAGQuery(BaseModel):
    query: str
    top_k: int = Field(default=5, ge=1, le=20)
    include_content: bool = True
    rerank: bool = True


class RAGResult(BaseModel):
    id: str
    title: str
    content: str
    similarity_score: float
    rerank_score: Optional[float] = None
    source_url: Optional[str] = None
    tags: List[str] = []


class RAGResponse(BaseModel):
    query: str
    results: List[RAGResult]
    total_count: int
    generated_answer: Optional[str] = None


class MindMapCreate(BaseModel):
    title: str = Field(..., max_length=255)
    description: Optional[str] = None
    source_knowledge_item_ids: Optional[List[str]] = []
    keywords: Optional[List[str]] = []


class MindMapResponse(BaseModel):
    id: str
    user_id: str
    title: str
    description: Optional[str] = None
    structure: Dict[str, Any]
    source_knowledge_item_ids: Optional[List[str]] = []
    is_generated: bool
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class LearningStats(BaseModel):
    total_knowledge_items: int
    mastered_items: int
    in_progress_items: int
    pending_review_count: int
    total_review_sessions: int
    average_accuracy: float
    review_streak_days: int
