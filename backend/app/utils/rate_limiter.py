from typing import Dict, Any, Optional
from datetime import datetime, timedelta
from collections import defaultdict
import hashlib
import json
from loguru import logger


class RateLimiter:
    def __init__(
        self,
        default_max_calls: int = 10,
        default_period_seconds: int = 60,
    ):
        self.default_max_calls = default_max_calls
        self.default_period_seconds = default_period_seconds
        self._request_counts: Dict[str, Dict[str, Any]] = defaultdict(
            lambda: {"count": 0, "reset_at": datetime.utcnow()}
        )
        self._processing_requests: Dict[str, datetime] = {}

    def _get_key(self, user_id: str, endpoint: str) -> str:
        key_str = f"{user_id}:{endpoint}"
        return hashlib.md5(key_str.encode()).hexdigest()

    def check_rate_limit(
        self,
        user_id: str,
        endpoint: str,
        max_calls: Optional[int] = None,
        period_seconds: Optional[int] = None,
    ) -> dict:
        max_calls = max_calls or self.default_max_calls
        period_seconds = period_seconds or self.default_period_seconds

        key = self._get_key(user_id, endpoint)
        now = datetime.utcnow()

        record = self._request_counts[key]

        if now >= record["reset_at"]:
            record["count"] = 0
            record["reset_at"] = now + timedelta(seconds=period_seconds)

        if record["count"] >= max_calls:
            reset_in = int((record["reset_at"] - now).total_seconds())
            return {
                "allowed": False,
                "remaining": 0,
                "reset_in": reset_in,
                "limit": max_calls,
            }

        record["count"] += 1
        remaining = max_calls - record["count"]

        return {
            "allowed": True,
            "remaining": remaining,
            "reset_in": int((record["reset_at"] - now).total_seconds()),
            "limit": max_calls,
        }

    def check_duplicate_request(
        self,
        user_id: str,
        request_signature: str,
        ttl_seconds: int = 30,
    ) -> dict:
        key = f"{user_id}:{request_signature}"
        now = datetime.utcnow()

        if key in self._processing_requests:
            request_time = self._processing_requests[key]
            elapsed = (now - request_time).total_seconds()

            if elapsed < ttl_seconds:
                return {
                    "is_duplicate": True,
                    "started_at": request_time.isoformat(),
                    "elapsed_seconds": round(elapsed, 2),
                }

        self._processing_requests[key] = now

        self._cleanup_expired_requests(ttl_seconds)

        return {
            "is_duplicate": False,
            "started_at": now.isoformat(),
        }

    def _cleanup_expired_requests(self, ttl_seconds: int) -> None:
        now = datetime.utcnow()
        expired_keys = [
            key for key, time in self._processing_requests.items()
            if (now - time).total_seconds() > ttl_seconds
        ]
        for key in expired_keys:
            del self._processing_requests[key]

    def mark_request_complete(
        self,
        user_id: str,
        request_signature: str,
    ) -> None:
        key = f"{user_id}:{request_signature}"
        if key in self._processing_requests:
            del self._processing_requests[key]

    def get_stats(self, user_id: Optional[str] = None) -> dict:
        if user_id:
            user_keys = [
                k for k in self._request_counts.keys()
                if k.startswith(hashlib.md5(f"{user_id}:".encode()).hexdigest()[:8])
            ]
            return {
                "user_id": user_id,
                "active_limits": len(user_keys),
                "processing_requests": len([
                    k for k in self._processing_requests.keys()
                    if k.startswith(f"{user_id}:")
                ]),
            }

        return {
            "total_limits_tracked": len(self._request_counts),
            "total_processing_requests": len(self._processing_requests),
        }


rate_limiter = RateLimiter(
    default_max_calls=30,
    default_period_seconds=60,
)


class RateLimitConfig:
    DEFAULT = {"max_calls": 30, "period_seconds": 60}

    KNOWLEDGE_CREATE = {"max_calls": 20, "period_seconds": 60}
    KNOWLEDGE_UPDATE = {"max_calls": 30, "period_seconds": 60}
    KNOWLEDGE_DELETE = {"max_calls": 10, "period_seconds": 60}

    CRAWLER_START = {"max_calls": 5, "period_seconds": 60}
    CRAWLER_SINGLE = {"max_calls": 10, "period_seconds": 60}

    MINDMAP_GENERATE = {"max_calls": 10, "period_seconds": 60}
    MINDMAP_REGENERATE = {"max_calls": 10, "period_seconds": 60}

    RAG_SEARCH = {"max_calls": 30, "period_seconds": 60}
    RAG_CHAT = {"max_calls": 20, "period_seconds": 60}

    REVIEW_START = {"max_calls": 20, "period_seconds": 60}
    REVIEW_SUBMIT = {"max_calls": 30, "period_seconds": 60}


def generate_request_signature(*args, **kwargs) -> str:
    signature_parts = []

    for arg in args:
        if isinstance(arg, (str, int, float, bool, type(None))):
            signature_parts.append(str(arg))

    for key, value in sorted(kwargs.items()):
        if isinstance(value, (str, int, float, bool, type(None))):
            signature_parts.append(f"{key}={value}")

    signature_str = "|".join(signature_parts)
    return hashlib.md5(signature_str.encode()).hexdigest()
