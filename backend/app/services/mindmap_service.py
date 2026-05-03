from typing import List, Optional, Dict, Any
from datetime import datetime
import json
import io
from loguru import logger

from app.models import KnowledgeItem, MindMap
from app.utils.validators import input_validator, ValidationError
from app.utils.errors import (
    AppError,
    ErrorCode,
    create_empty_content_error,
    create_validation_error,
)
from app.utils.logging import structured_logger
from app.services.llm_service import llm_service


class MindMapStructureValidator:
    MAX_NODES = 500
    MAX_DEPTH = 10
    MAX_TEXT_LENGTH = 500
    MIN_REQUIRED_FIELDS = {"id", "text"}

    @classmethod
    def validate(cls, structure: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(structure, dict):
            raise AppError(
                message="思维导图结构必须是对象",
                code=ErrorCode.VALIDATION_ERROR,
                status_code=400,
                user_message="思维导图格式无效，请检查数据",
            )

        root = structure.get("root")
        if not root:
            raise AppError(
                message="思维导图缺少root节点",
                code=ErrorCode.VALIDATION_ERROR,
                status_code=400,
                user_message="思维导图格式无效，缺少根节点",
            )

        nodes_count = [0]

        def validate_node(node: Any, depth: int = 0) -> bool:
            if nodes_count[0] >= cls.MAX_NODES:
                raise AppError(
                    message=f"思维导图节点数量超过限制 ({cls.MAX_NODES})",
                    code=ErrorCode.VALIDATION_ERROR,
                    status_code=400,
                    user_message=f"思维导图节点过多，最多支持{cls.MAX_NODES}个节点",
                )

            if depth > cls.MAX_DEPTH:
                raise AppError(
                    message=f"思维导图深度超过限制 ({cls.MAX_DEPTH})",
                    code=ErrorCode.VALIDATION_ERROR,
                    status_code=400,
                    user_message=f"思维导图层级过深，最多支持{cls.MAX_DEPTH}层",
                )

            if not isinstance(node, dict):
                raise AppError(
                    message=f"节点格式无效 (深度 {depth})",
                    code=ErrorCode.VALIDATION_ERROR,
                    status_code=400,
                    user_message="思维导图节点格式无效",
                )

            for field in cls.MIN_REQUIRED_FIELDS:
                if field not in node:
                    raise AppError(
                        message=f"节点缺少必需字段: {field} (深度 {depth})",
                        code=ErrorCode.VALIDATION_ERROR,
                        status_code=400,
                        user_message=f"思维导图节点格式无效，缺少{field}字段",
                    )

            node_id = node.get("id", "")
            if not node_id or len(node_id) > 100:
                raise AppError(
                    message="节点ID无效",
                    code=ErrorCode.VALIDATION_ERROR,
                    status_code=400,
                    user_message="思维导图节点ID无效",
                )

            text = node.get("text", "")
            if not text or not text.strip():
                raise AppError(
                    message="节点文本不能为空",
                    code=ErrorCode.VALIDATION_ERROR,
                    status_code=400,
                    user_message="思维导图节点文本不能为空",
                )

            if len(text) > cls.MAX_TEXT_LENGTH:
                raise AppError(
                    message=f"节点文本过长 (长度: {len(text)}, 最大: {cls.MAX_TEXT_LENGTH})",
                    code=ErrorCode.VALIDATION_ERROR,
                    status_code=400,
                    user_message=f"思维导图节点文本过长，最多{cls.MAX_TEXT_LENGTH}个字符",
                )

            children = node.get("children", [])
            if not isinstance(children, list):
                raise AppError(
                    message="children字段必须是数组",
                    code=ErrorCode.VALIDATION_ERROR,
                    status_code=400,
                    user_message="思维导图子节点格式无效",
                )

            nodes_count[0] += 1

            for child in children:
                validate_node(child, depth + 1)

            return True

        try:
            validate_node(root, 0)
        except AppError:
            raise
        except Exception as e:
            raise AppError(
                message=f"思维导图结构验证失败: {str(e)}",
                code=ErrorCode.VALIDATION_ERROR,
                status_code=400,
                user_message="思维导图格式验证失败",
            )

        return structure

    @classmethod
    def normalize(cls, structure: Dict[str, Any]) -> Dict[str, Any]:
        def normalize_node(node: Dict[str, Any]) -> Dict[str, Any]:
            normalized = {
                "id": node.get("id", ""),
                "text": node.get("text", "").strip(),
            }

            children = node.get("children", [])
            if children and isinstance(children, list):
                normalized["children"] = [normalize_node(child) for child in children]

            metadata = node.get("metadata")
            if metadata and isinstance(metadata, dict):
                normalized["metadata"] = metadata

            return normalized

        root = structure.get("root", {})
        return {
            "root": normalize_node(root),
            "version": "1.0",
            "normalized_at": datetime.utcnow().isoformat(),
        }


class KnowledgeItemContentHelper:
    MAX_CONTENT_PER_ITEM = 1500
    MAX_ITEMS = 20
    MIN_CONTENT_LENGTH = 50

    @classmethod
    def build_contents_from_items(
        cls,
        items: List[KnowledgeItem],
        max_content_per_item: int = None,
    ) -> List[str]:
        max_length = max_content_per_item or cls.MAX_CONTENT_PER_ITEM
        contents = []

        for item in items:
            if not item.content or len(item.content.strip()) < cls.MIN_CONTENT_LENGTH:
                continue

            content_parts = [f"标题: {item.title}"]

            if item.summary and item.summary.strip():
                content_parts.append(f"摘要: {item.summary}")

            content_trimmed = item.content[:max_length]
            if len(item.content) > max_length:
                content_trimmed += "..."
            content_parts.append(f"内容: {content_trimmed}")

            if item.tags:
                content_parts.append(f"标签: {', '.join(item.tags)}")

            if item.categories:
                content_parts.append(f"分类: {', '.join(item.categories)}")

            contents.append("\n".join(content_parts))

        return contents

    @classmethod
    def validate_and_extract(
        cls,
        items: List[KnowledgeItem],
        min_items: int = 1,
    ) -> List[str]:
        if len(items) < min_items:
            raise create_empty_content_error(
                resource_type="知识项",
                min_length=None,
            )

        contents = cls.build_contents_from_items(items)

        if not contents:
            raise AppError(
                message="所有知识项的有效内容都不足",
                code=ErrorCode.INSUFFICIENT_CONTENT,
                status_code=400,
                user_message="选中的知识项内容过少，无法生成思维导图",
            )

        return contents


class MindMapExporter:
    @staticmethod
    def to_json(structure: Dict[str, Any], title: str = "") -> str:
        export_data = {
            "title": title,
            "exported_at": datetime.utcnow().isoformat(),
            "structure": structure,
        }
        return json.dumps(export_data, ensure_ascii=False, indent=2)

    @staticmethod
    def to_markdown(structure: Dict[str, Any], title: str = "") -> str:
        lines = []

        if title:
            lines.append(f"# {title}")
            lines.append("")

        def render_node(node: Dict[str, Any], depth: int = 0) -> None:
            prefix = "#" * (depth + 2)
            text = node.get("text", "")
            lines.append(f"{prefix} {text}")
            lines.append("")

            children = node.get("children", [])
            for child in children:
                render_node(child, depth + 1)

        root = structure.get("root", {})
        render_node(root, 0)

        return "\n".join(lines)

    @staticmethod
    def to_opml(structure: Dict[str, Any], title: str = "") -> str:
        lines = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<opml version="2.0">',
            "  <head>",
        ]

        if title:
            lines.append(f"    <title>{title}</title>")
        lines.append(f"    <dateCreated>{datetime.utcnow().isoformat()}</dateCreated>")
        lines.append("  </head>")
        lines.append("  <body>")

        def render_outline(node: Dict[str, Any], indent: str = "    ") -> None:
            text = node.get("text", "").replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
            children = node.get("children", [])

            if children:
                lines.append(f'{indent}<outline text="{text}">')
                for child in children:
                    render_outline(child, indent + "  ")
                lines.append(f"{indent}</outline>")
            else:
                lines.append(f'{indent}<outline text="{text}"/>')

        root = structure.get("root", {})
        render_outline(root)

        lines.append("  </body>")
        lines.append("</opml>")

        return "\n".join(lines)

    @staticmethod
    def to_mermaid(structure: Dict[str, Any], title: str = "") -> str:
        lines = []

        if title:
            lines.append(f"mindmap")
            lines.append(f"  title {title}")
        else:
            lines.append("mindmap")

        node_counter = [0]

        def get_node_id() -> str:
            node_counter[0] += 1
            return f"node_{node_counter[0]}"

        def render_node(node: Dict[str, Any], indent: int = 2) -> str:
            text = node.get("text", "").replace('"', '\\"')
            children = node.get("children", [])

            result = [" " * indent + f'{text}']

            for child in children:
                child_lines = render_node(child, indent + 2)
                for line in child_lines.split('\n'):
                    result.append(line)

            return "\n".join(result)

        root = structure.get("root", {})
        root_text = root.get("text", "Root").replace('"', '\\"')
        lines.append(f"  {root_text}")

        for child in root.get("children", []):
            child_rendered = render_node(child, 4)
            for line in child_rendered.split('\n'):
                lines.append(line)

        return "\n".join(lines)


class MindMapService:
    def __init__(self):
        self.structure_validator = MindMapStructureValidator()
        self.content_helper = KnowledgeItemContentHelper()
        self.exporter = MindMapExporter()

    async def generate_from_items(
        self,
        items: List[KnowledgeItem],
        title: str,
        keywords: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        contents = self.content_helper.validate_and_extract(items)

        structure = await llm_service.generate_mindmap_structure(
            title=title,
            contents=contents,
            keywords=keywords or [],
        )

        validated_structure = self.structure_validator.validate(structure)
        normalized_structure = self.structure_validator.normalize(validated_structure)

        return normalized_structure

    async def update_structure(
        self,
        mindmap: MindMap,
        new_structure: Dict[str, Any],
    ) -> MindMap:
        validated = self.structure_validator.validate(new_structure)
        normalized = self.structure_validator.normalize(validated)

        mindmap.structure = normalized
        return mindmap

    def export(
        self,
        structure: Dict[str, Any],
        title: str,
        format: str = "json",
    ) -> str:
        format_lower = format.lower()

        if format_lower == "json":
            return self.exporter.to_json(structure, title)
        elif format_lower == "markdown" or format_lower == "md":
            return self.exporter.to_markdown(structure, title)
        elif format_lower == "opml":
            return self.exporter.to_opml(structure, title)
        elif format_lower == "mermaid":
            return self.exporter.to_mermaid(structure, title)
        else:
            raise create_validation_error(
                message=f"不支持的导出格式: {format}",
                field="format",
                user_message="支持的导出格式: json, markdown, opml, mermaid",
            )

    def get_related_knowledge_items(
        self,
        mindmap: MindMap,
        all_items: List[KnowledgeItem],
    ) -> Dict[str, List[Dict[str, Any]]]:
        source_ids = mindmap.source_knowledge_item_ids or []
        source_items = []
        other_items = []

        for item in all_items:
            item_data = {
                "id": item.id,
                "title": item.title,
                "summary": item.summary,
                "tags": item.tags or [],
            }
            if item.id in source_ids:
                source_items.append(item_data)
            else:
                other_items.append(item_data)

        return {
            "source_items": source_items,
            "other_items": other_items,
        }

    def add_node(
        self,
        structure: Dict[str, Any],
        parent_node_id: str,
        new_node: Dict[str, Any],
    ) -> Dict[str, Any]:
        def find_and_add(node: Dict[str, Any]) -> bool:
            if node.get("id") == parent_node_id:
                children = node.get("children", [])
                if not isinstance(children, list):
                    node["children"] = []
                node["children"].append(new_node)
                return True

            for child in node.get("children", []):
                if find_and_add(child):
                    return True
            return False

        root = structure.get("root", {})
        if not find_and_add(root):
            raise AppError(
                message=f"未找到父节点: {parent_node_id}",
                code=ErrorCode.NOT_FOUND,
                status_code=404,
                user_message="指定的父节点不存在",
            )

        return self.structure_validator.normalize(structure)

    def update_node(
        self,
        structure: Dict[str, Any],
        node_id: str,
        updates: Dict[str, Any],
    ) -> Dict[str, Any]:
        def find_and_update(node: Dict[str, Any]) -> bool:
            if node.get("id") == node_id:
                if "text" in updates:
                    node["text"] = updates["text"]
                if "metadata" in updates:
                    node["metadata"] = updates.get("metadata", {})
                return True

            for child in node.get("children", []):
                if find_and_update(child):
                    return True
            return False

        root = structure.get("root", {})
        if not find_and_update(root):
            raise AppError(
                message=f"未找到节点: {node_id}",
                code=ErrorCode.NOT_FOUND,
                status_code=404,
                user_message="指定的节点不存在",
            )

        return self.structure_validator.normalize(structure)

    def delete_node(
        self,
        structure: Dict[str, Any],
        node_id: str,
    ) -> Dict[str, Any]:
        root = structure.get("root", {})

        if root.get("id") == node_id:
            raise AppError(
                message="不能删除根节点",
                code=ErrorCode.VALIDATION_ERROR,
                status_code=400,
                user_message="无法删除思维导图的根节点",
            )

        def find_and_delete(node: Dict[str, Any]) -> bool:
            children = node.get("children", [])
            if not isinstance(children, list):
                return False

            for i, child in enumerate(children):
                if child.get("id") == node_id:
                    del children[i]
                    return True
                if find_and_delete(child):
                    return True
            return False

        if not find_and_delete(root):
            raise AppError(
                message=f"未找到节点: {node_id}",
                code=ErrorCode.NOT_FOUND,
                status_code=404,
                user_message="指定的节点不存在",
            )

        return self.structure_validator.normalize(structure)


mindmap_service = MindMapService()
