from typing import Optional, Dict, Any
from enum import Enum
from loguru import logger


class ErrorCode(Enum):
    VALIDATION_ERROR = "VALIDATION_ERROR"
    NOT_FOUND = "NOT_FOUND"
    UNAUTHORIZED = "UNAUTHORIZED"
    FORBIDDEN = "FORBIDDEN"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    RATE_LIMIT_EXCEEDED = "RATE_LIMIT_EXCEEDED"
    DUPLICATE_REQUEST = "DUPLICATE_REQUEST"
    EMPTY_CONTENT = "EMPTY_CONTENT"
    INSUFFICIENT_CONTENT = "INSUFFICIENT_CONTENT"
    LLM_ERROR = "LLM_ERROR"
    DATABASE_ERROR = "DATABASE_ERROR"
    CRAWLER_ERROR = "CRAWLER_ERROR"


class AppError(Exception):
    def __init__(
        self,
        message: str,
        code: ErrorCode = ErrorCode.INTERNAL_ERROR,
        status_code: int = 500,
        details: Optional[Dict[str, Any]] = None,
        user_message: Optional[str] = None,
    ):
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details or {}
        self.user_message = user_message or message
        super().__init__(message)


def create_validation_error(
    message: str,
    field: Optional[str] = None,
    user_message: Optional[str] = None,
) -> AppError:
    return AppError(
        message=message,
        code=ErrorCode.VALIDATION_ERROR,
        status_code=400,
        details={"field": field} if field else {},
        user_message=user_message or message,
    )


def create_not_found_error(
    resource_type: str,
    resource_id: Optional[str] = None,
) -> AppError:
    if resource_id:
        message = f"{resource_type}不存在: {resource_id}"
        user_message = f"您访问的{resource_type}不存在或已被删除"
    else:
        message = f"{resource_type}不存在"
        user_message = f"您访问的{resource_type}不存在"

    return AppError(
        message=message,
        code=ErrorCode.NOT_FOUND,
        status_code=404,
        user_message=user_message,
    )


def create_empty_content_error(
    resource_type: str = "内容",
    min_length: Optional[int] = None,
) -> AppError:
    if min_length:
        user_message = f"{resource_type}内容过少，至少需要{min_length}个字符"
    else:
        user_message = f"{resource_type}不能为空"

    return AppError(
        message=f"{resource_type}为空或内容不足",
        code=ErrorCode.EMPTY_CONTENT,
        status_code=400,
        user_message=user_message,
    )


def create_rate_limit_error(
    retry_after: Optional[int] = None,
) -> AppError:
    user_message = "请求过于频繁，请稍后再试"
    if retry_after:
        user_message += f"（{retry_after}秒后可重试）"

    return AppError(
        message="Rate limit exceeded",
        code=ErrorCode.RATE_LIMIT_EXCEEDED,
        status_code=429,
        details={"retry_after": retry_after} if retry_after else {},
        user_message=user_message,
    )


def create_duplicate_request_error(
    request_id: Optional[str] = None,
) -> AppError:
    return AppError(
        message=f"Duplicate request: {request_id}" if request_id else "Duplicate request",
        code=ErrorCode.DUPLICATE_REQUEST,
        status_code=429,
        user_message="请求处理中，请不要重复提交",
    )


def create_llm_error(
    original_error: Optional[Exception] = None,
) -> AppError:
    error_msg = str(original_error) if original_error else "LLM服务调用失败"
    return AppError(
        message=f"LLM Error: {error_msg}",
        code=ErrorCode.LLM_ERROR,
        status_code=503,
        user_message="AI服务暂时不可用，请稍后重试",
    )


def create_crawler_error(
    url: str,
    original_error: Optional[Exception] = None,
) -> AppError:
    error_msg = str(original_error) if original_error else "抓取失败"
    return AppError(
        message=f"Crawler error for {url}: {error_msg}",
        code=ErrorCode.CRAWLER_ERROR,
        status_code=500,
        details={"url": url},
        user_message=f"无法抓取该URL的内容，请检查URL是否正确",
    )


def log_error(error: AppError, context: Optional[Dict[str, Any]] = None) -> None:
    log_data = {
        "error_code": error.code.value,
        "status_code": error.status_code,
        "message": error.message,
        "details": error.details,
    }
    if context:
        log_data["context"] = context

    if error.status_code >= 500:
        logger.error(log_data)
    elif error.status_code >= 400:
        logger.warning(log_data)
    else:
        logger.info(log_data)


def format_error_response(error: AppError) -> Dict[str, Any]:
    return {
        "success": False,
        "error": {
            "code": error.code.value,
            "message": error.user_message,
            "details": error.details,
        },
    }
