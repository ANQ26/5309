from typing import Optional, List, Dict, Any
from urllib.parse import urlparse
from loguru import logger


class ValidationError(Exception):
    def __init__(self, message: str, field: Optional[str] = None, code: str = "validation_error"):
        self.message = message
        self.field = field
        self.code = code
        super().__init__(message)


class InputValidator:
    MAX_TITLE_LENGTH = 255
    MAX_CONTENT_LENGTH = 500000
    MAX_DESCRIPTION_LENGTH = 2000
    MAX_KEYWORD_LENGTH = 100
    MAX_KEYWORDS_COUNT = 50
    MAX_TAG_LENGTH = 100
    MAX_TAGS_COUNT = 50
    MAX_URL_LENGTH = 2000
    MAX_IDS_COUNT = 100
    MIN_TITLE_LENGTH = 1
    MIN_CONTENT_LENGTH = 10
    MAX_DEPTH = 10
    MIN_DEPTH = 1
    MAX_TOP_K = 50
    MIN_TOP_K = 1

    @classmethod
    def validate_title(cls, title: str, field_name: str = "title") -> str:
        if not title or not title.strip():
            raise ValidationError(
                message=f"{field_name}不能为空",
                field=field_name,
                code="empty_value",
            )

        title_stripped = title.strip()

        if len(title_stripped) < cls.MIN_TITLE_LENGTH:
            raise ValidationError(
                message=f"{field_name}长度至少为{cls.MIN_TITLE_LENGTH}个字符",
                field=field_name,
                code="too_short",
            )

        if len(title_stripped) > cls.MAX_TITLE_LENGTH:
            raise ValidationError(
                message=f"{field_name}长度不能超过{cls.MAX_TITLE_LENGTH}个字符，当前为{len(title_stripped)}个字符",
                field=field_name,
                code="too_long",
            )

        return title_stripped

    @classmethod
    def validate_content(cls, content: str, field_name: str = "content", min_length: int = None) -> str:
        if not content or not content.strip():
            raise ValidationError(
                message=f"{field_name}不能为空",
                field=field_name,
                code="empty_value",
            )

        content_stripped = content.strip()
        actual_min = min_length if min_length is not None else cls.MIN_CONTENT_LENGTH

        if len(content_stripped) < actual_min:
            raise ValidationError(
                message=f"{field_name}内容过少，至少需要{actual_min}个字符",
                field=field_name,
                code="content_too_short",
            )

        if len(content_stripped) > cls.MAX_CONTENT_LENGTH:
            raise ValidationError(
                message=f"{field_name}长度不能超过{cls.MAX_CONTENT_LENGTH}个字符，当前为{len(content_stripped)}个字符",
                field=field_name,
                code="too_long",
            )

        return content_stripped

    @classmethod
    def validate_description(cls, description: Optional[str], field_name: str = "description") -> Optional[str]:
        if description is None:
            return None

        description_stripped = description.strip()

        if len(description_stripped) > cls.MAX_DESCRIPTION_LENGTH:
            raise ValidationError(
                message=f"{field_name}长度不能超过{cls.MAX_DESCRIPTION_LENGTH}个字符，当前为{len(description_stripped)}个字符",
                field=field_name,
                code="too_long",
            )

        return description_stripped if description_stripped else None

    @classmethod
    def validate_url(cls, url: str, field_name: str = "url") -> str:
        if not url or not url.strip():
            raise ValidationError(
                message=f"{field_name}不能为空",
                field=field_name,
                code="empty_value",
            )

        url_stripped = url.strip()

        if len(url_stripped) > cls.MAX_URL_LENGTH:
            raise ValidationError(
                message=f"{field_name}长度不能超过{cls.MAX_URL_LENGTH}个字符",
                field=field_name,
                code="too_long",
            )

        try:
            parsed = urlparse(url_stripped)
            if not parsed.scheme or not parsed.netloc:
                raise ValidationError(
                    message=f"{field_name}格式无效，请输入有效的URL（需包含http://或https://）",
                    field=field_name,
                    code="invalid_format",
                )

            if parsed.scheme not in ["http", "https"]:
                raise ValidationError(
                    message=f"{field_name}仅支持http和https协议",
                    field=field_name,
                    code="invalid_protocol",
                )

        except ValidationError:
            raise
        except Exception as e:
            raise ValidationError(
                message=f"{field_name}格式无效: {str(e)}",
                field=field_name,
                code="invalid_format",
            )

        return url_stripped

    @classmethod
    def validate_keywords(cls, keywords: Optional[List[str]], field_name: str = "keywords") -> List[str]:
        if keywords is None or len(keywords) == 0:
            return []

        if len(keywords) > cls.MAX_KEYWORDS_COUNT:
            raise ValidationError(
                message=f"{field_name}数量不能超过{cls.MAX_KEYWORDS_COUNT}个",
                field=field_name,
                code="too_many_items",
            )

        validated_keywords = []
        for i, keyword in enumerate(keywords):
            if not keyword or not keyword.strip():
                continue

            keyword_stripped = keyword.strip()

            if len(keyword_stripped) > cls.MAX_KEYWORD_LENGTH:
                raise ValidationError(
                    message=f"第{i+1}个{field_name}长度不能超过{cls.MAX_KEYWORD_LENGTH}个字符",
                    field=field_name,
                    code="too_long",
                )

            validated_keywords.append(keyword_stripped)

        return validated_keywords

    @classmethod
    def validate_tags(cls, tags: Optional[List[str]], field_name: str = "tags") -> List[str]:
        if tags is None or len(tags) == 0:
            return []

        if len(tags) > cls.MAX_TAGS_COUNT:
            raise ValidationError(
                message=f"{field_name}数量不能超过{cls.MAX_TAGS_COUNT}个",
                field=field_name,
                code="too_many_items",
            )

        validated_tags = []
        for i, tag in enumerate(tags):
            if not tag or not tag.strip():
                continue

            tag_stripped = tag.strip()

            if len(tag_stripped) > cls.MAX_TAG_LENGTH:
                raise ValidationError(
                    message=f"第{i+1}个{field_name}长度不能超过{cls.MAX_TAG_LENGTH}个字符",
                    field=field_name,
                    code="too_long",
                )

            validated_tags.append(tag_stripped)

        return validated_tags

    @classmethod
    def validate_ids(cls, ids: Optional[List[str]], field_name: str = "ids", max_count: int = None) -> List[str]:
        if ids is None or len(ids) == 0:
            return []

        actual_max = max_count if max_count is not None else cls.MAX_IDS_COUNT

        if len(ids) > actual_max:
            raise ValidationError(
                message=f"{field_name}数量不能超过{actual_max}个",
                field=field_name,
                code="too_many_items",
            )

        validated_ids = []
        seen_ids = set()

        for i, item_id in enumerate(ids):
            if not item_id or not item_id.strip():
                continue

            id_stripped = item_id.strip()

            if id_stripped in seen_ids:
                continue

            if len(id_stripped) > 100:
                raise ValidationError(
                    message=f"第{i+1}个{field_name}格式无效",
                    field=field_name,
                    code="invalid_format",
                )

            seen_ids.add(id_stripped)
            validated_ids.append(id_stripped)

        return validated_ids

    @classmethod
    def validate_depth(cls, depth: int, field_name: str = "max_depth") -> int:
        if depth < cls.MIN_DEPTH:
            raise ValidationError(
                message=f"{field_name}不能小于{cls.MIN_DEPTH}",
                field=field_name,
                code="too_small",
            )

        if depth > cls.MAX_DEPTH:
            raise ValidationError(
                message=f"{field_name}不能大于{cls.MAX_DEPTH}",
                field=field_name,
                code="too_large",
            )

        return depth

    @classmethod
    def validate_top_k(cls, top_k: int, field_name: str = "top_k") -> int:
        if top_k < cls.MIN_TOP_K:
            raise ValidationError(
                message=f"{field_name}不能小于{cls.MIN_TOP_K}",
                field=field_name,
                code="too_small",
            )

        if top_k > cls.MAX_TOP_K:
            raise ValidationError(
                message=f"{field_name}不能大于{cls.MAX_TOP_K}",
                field=field_name,
                code="too_large",
            )

        return top_k

    @classmethod
    def validate_pagination(
        cls,
        skip: int = 0,
        limit: int = 20,
        max_limit: int = 100,
        default_limit: int = 20,
    ) -> tuple[int, int]:
        if skip < 0:
            skip = 0

        if limit < 1:
            limit = default_limit

        if limit > max_limit:
            limit = max_limit

        return skip, limit


input_validator = InputValidator()
