from typing import Dict, Any, Optional
from datetime import datetime
from loguru import logger
import json
from functools import wraps
import time
import traceback


class StructuredLogger:
    def __init__(self):
        self._request_id_counter = 0

    def _generate_request_id(self) -> str:
        self._request_id_counter += 1
        timestamp = datetime.utcnow().strftime("%Y%m%d%H%M%S")
        return f"{timestamp}_{self._request_id_counter:06d}"

    def _format_log_record(
        self,
        level: str,
        event: str,
        message: str,
        user_id: Optional[str] = None,
        request_id: Optional[str] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        record = {
            "timestamp": datetime.utcnow().isoformat(),
            "level": level.upper(),
            "event": event,
            "message": message,
        }

        if user_id:
            record["user_id"] = user_id

        if request_id:
            record["request_id"] = request_id

        if extra:
            record.update(extra)

        return record

    def info(
        self,
        event: str,
        message: str,
        user_id: Optional[str] = None,
        request_id: Optional[str] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> None:
        record = self._format_log_record("INFO", event, message, user_id, request_id, extra)
        logger.info(json.dumps(record, ensure_ascii=False))

    def warning(
        self,
        event: str,
        message: str,
        user_id: Optional[str] = None,
        request_id: Optional[str] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> None:
        record = self._format_log_record("WARNING", event, message, user_id, request_id, extra)
        logger.warning(json.dumps(record, ensure_ascii=False))

    def error(
        self,
        event: str,
        message: str,
        user_id: Optional[str] = None,
        request_id: Optional[str] = None,
        extra: Optional[Dict[str, Any]] = None,
        exception: Optional[Exception] = None,
    ) -> None:
        if exception:
            extra = extra or {}
            extra["exception_type"] = type(exception).__name__
            extra["exception_message"] = str(exception)
            extra["traceback"] = traceback.format_exc()

        record = self._format_log_record("ERROR", event, message, user_id, request_id, extra)
        logger.error(json.dumps(record, ensure_ascii=False))

    def debug(
        self,
        event: str,
        message: str,
        user_id: Optional[str] = None,
        request_id: Optional[str] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> None:
        record = self._format_log_record("DEBUG", event, message, user_id, request_id, extra)
        logger.debug(json.dumps(record, ensure_ascii=False))


structured_logger = StructuredLogger()


def log_api_call(
    endpoint: str,
    method: str = "POST",
):
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            start_time = time.time()
            request_id = structured_logger._generate_request_id()

            user_id = kwargs.get("user_id") or "unknown"

            structured_logger.info(
                event="API_CALL_START",
                message=f"{method} {endpoint} 开始处理",
                user_id=user_id,
                request_id=request_id,
                extra={"endpoint": endpoint, "method": method},
            )

            try:
                result = await func(*args, **kwargs)

                duration = time.time() - start_time

                structured_logger.info(
                    event="API_CALL_SUCCESS",
                    message=f"{method} {endpoint} 处理成功",
                    user_id=user_id,
                    request_id=request_id,
                    extra={
                        "endpoint": endpoint,
                        "method": method,
                        "duration_ms": round(duration * 1000, 2),
                    },
                )

                return result

            except Exception as e:
                duration = time.time() - start_time

                structured_logger.error(
                    event="API_CALL_FAILED",
                    message=f"{method} {endpoint} 处理失败",
                    user_id=user_id,
                    request_id=request_id,
                    extra={
                        "endpoint": endpoint,
                        "method": method,
                        "duration_ms": round(duration * 1000, 2),
                    },
                    exception=e,
                )

                raise

        return wrapper

    return decorator


def log_service_call(
    service_name: str,
    operation: str,
):
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            start_time = time.time()

            structured_logger.debug(
                event="SERVICE_CALL_START",
                message=f"{service_name}.{operation} 开始执行",
                extra={"service": service_name, "operation": operation},
            )

            try:
                result = await func(*args, **kwargs)

                duration = time.time() - start_time

                structured_logger.debug(
                    event="SERVICE_CALL_SUCCESS",
                    message=f"{service_name}.{operation} 执行成功",
                    extra={
                        "service": service_name,
                        "operation": operation,
                        "duration_ms": round(duration * 1000, 2),
                    },
                )

                return result

            except Exception as e:
                duration = time.time() - start_time

                structured_logger.error(
                    event="SERVICE_CALL_FAILED",
                    message=f"{service_name}.{operation} 执行失败",
                    extra={
                        "service": service_name,
                        "operation": operation,
                        "duration_ms": round(duration * 1000, 2),
                    },
                    exception=e,
                )

                raise

        return wrapper

    return decorator
