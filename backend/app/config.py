from functools import lru_cache
from typing import List
from pydantic import Field
from pydantic_settings import BaseSettings
from typing import Optional


class Settings(BaseSettings):
    APP_NAME: str = "多模态语义知识内化系统"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = True

    DATABASE_URL: str = Field(
        default="postgresql+asyncpg://postgres:password@localhost:5432/knowledge_system"
    )

    REDIS_URL: str = Field(default="redis://localhost:6379/0")

    OPENAI_API_KEY: Optional[str] = None
    OPENAI_MODEL: str = "gpt-4-turbo-preview"
    OPENAI_EMBEDDING_MODEL: str = "text-embedding-3-large"

    CHROMA_PERSIST_DIRECTORY: str = "./data/chroma"

    CRAWLER_MAX_DEPTH: int = 3
    CRAWLER_TIMEOUT: int = 30
    CRAWLER_USER_AGENT: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    )

    EBBINGHAUS_INTERVALS: List[int] = Field(default=[1, 24, 48, 168, 336, 720])

    SECRET_KEY: str = "your-secret-key-here-at-least-32-chars-long"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
