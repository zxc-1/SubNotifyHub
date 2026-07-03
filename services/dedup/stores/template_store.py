"""规则模板存储

管理评分规则模板，支持内置模板和自定义模板。

Validates: Requirements 18.1, 18.2, 18.3, 18.4, 18.5, 18.6
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.data_paths import resolve_file_with_data_fallback
from core.logging import get_biz_logger

from ..models.scoring import (
    AdultScoringWeights,
    NormalScoringWeights,
    ScoringConfig,
)

biz = get_biz_logger(__name__)


@dataclass
class RuleTemplate:
    """规则模板"""

    name: str
    display_name: str
    description: str
    is_builtin: bool = False
    normal_weights: NormalScoringWeights = field(default_factory=NormalScoringWeights)
    adult_weights: AdultScoringWeights = field(default_factory=AdultScoringWeights)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "display_name": self.display_name,
            "description": self.description,
            "is_builtin": self.is_builtin,
            "normal_weights": self.normal_weights.to_dict(),
            "adult_weights": self.adult_weights.to_dict(),
        }

    def to_scoring_config(self) -> ScoringConfig:
        """转换为评分配置"""
        return ScoringConfig(
            normal_weights=self.normal_weights,
            adult_weights=self.adult_weights,
        )

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "RuleTemplate":
        return cls(
            name=data.get("name", ""),
            display_name=data.get("display_name", ""),
            description=data.get("description", ""),
            is_builtin=data.get("is_builtin", False),
            normal_weights=NormalScoringWeights.from_dict(data.get("normal_weights", {})),
            adult_weights=AdultScoringWeights.from_dict(data.get("adult_weights", {})),
        )


# ============================================================================
# 内置模板定义
# ============================================================================

# 画质优先模板 - 分辨率和编码权重最高
QUALITY_FIRST_TEMPLATE = RuleTemplate(
    name="quality_first",
    display_name="画质优先",
    description="分辨率和编码权重最高，适合追求最佳画质的用户",
    is_builtin=True,
    normal_weights=NormalScoringWeights(
        resolution=40,  # 提高分辨率权重
        codec=25,  # 提高编码权重
        source=15,
        hdr=10,
        audio=5,
        release_group=5,
    ),
    adult_weights=AdultScoringWeights(
        subtitle=15,
        mosaic=15,
        resolution=35,  # 提高分辨率权重
        source=20,
        studio=5,
        special_tags=10,
    ),
)

# 中字优先模板 - 字幕权重最高（成人内容）
SUBTITLE_FIRST_TEMPLATE = RuleTemplate(
    name="subtitle_first",
    display_name="中字优先",
    description="字幕权重最高，适合需要中文字幕的用户",
    is_builtin=True,
    normal_weights=NormalScoringWeights(
        resolution=25,
        codec=15,
        source=15,
        hdr=10,
        audio=10,
        release_group=25,  # 发布组可能影响字幕
    ),
    adult_weights=AdultScoringWeights(
        subtitle=45,  # 大幅提高字幕权重
        mosaic=15,
        resolution=15,
        source=10,
        studio=5,
        special_tags=10,
    ),
)

# 体积优先模板 - 优先保留小文件
SIZE_FIRST_TEMPLATE = RuleTemplate(
    name="size_first",
    display_name="体积优先",
    description="优先保留小文件，适合存储空间有限的用户",
    is_builtin=True,
    normal_weights=NormalScoringWeights(
        resolution=15,
        codec=25,  # HEVC 编码更小
        source=10,
        hdr=5,
        audio=5,
        release_group=40,  # 负相关：大文件得分低
    ),
    adult_weights=AdultScoringWeights(
        subtitle=20,
        mosaic=15,
        resolution=10,
        source=10,
        studio=5,
        special_tags=40,  # 用于体积评分
    ),
)

# 来源优先模板 - REMUX/原盘权重最高
SOURCE_FIRST_TEMPLATE = RuleTemplate(
    name="source_first",
    display_name="来源优先",
    description="REMUX/原盘权重最高，适合追求原始质量的用户",
    is_builtin=True,
    normal_weights=NormalScoringWeights(
        resolution=20,
        codec=15,
        source=40,  # 大幅提高来源权重
        hdr=10,
        audio=10,
        release_group=5,
    ),
    adult_weights=AdultScoringWeights(
        subtitle=15,
        mosaic=15,
        resolution=15,
        source=40,  # 大幅提高来源权重
        studio=5,
        special_tags=10,
    ),
)

# 默认模板 - 平衡各维度
DEFAULT_TEMPLATE = RuleTemplate(
    name="default",
    display_name="默认",
    description="平衡各维度权重，适合大多数用户",
    is_builtin=True,
    normal_weights=NormalScoringWeights(),  # 使用默认权重
    adult_weights=AdultScoringWeights(),  # 使用默认权重
)

# 所有内置模板
BUILTIN_TEMPLATES: Dict[str, RuleTemplate] = {
    "default": DEFAULT_TEMPLATE,
    "quality_first": QUALITY_FIRST_TEMPLATE,
    "subtitle_first": SUBTITLE_FIRST_TEMPLATE,
    "size_first": SIZE_FIRST_TEMPLATE,
    "source_first": SOURCE_FIRST_TEMPLATE,
}


# ============================================================================
# 模板存储类
# ============================================================================


class TemplateStoreError(Exception):
    """模板存储错误"""

    pass


def _validate_template_weight_values(template: RuleTemplate) -> None:
    for weights in (template.normal_weights, template.adult_weights):
        for value in weights.to_dict().values():
            if isinstance(value, bool) or not isinstance(value, int):
                raise TemplateStoreError("Template weights must be integers")


def _validate_custom_template(template: RuleTemplate) -> None:
    if not isinstance(template.name, str):
        raise TemplateStoreError("Template name must be a string")

    if not template.name.strip():
        raise TemplateStoreError("Template name cannot be blank")

    if not isinstance(template.display_name, str) or not isinstance(template.description, str):
        raise TemplateStoreError("Template text fields must be strings")

    _validate_template_weight_values(template)


def _clone_template(template: RuleTemplate) -> RuleTemplate:
    return RuleTemplate.from_dict(template.to_dict())


def _load_custom_template_from_data(name: str, template_data: Any) -> RuleTemplate:
    if name in BUILTIN_TEMPLATES:
        raise TemplateStoreError(f"Cannot load custom template with builtin name: {name}")

    if not isinstance(template_data, dict):
        raise TemplateStoreError("Custom template must be an object")

    normal_weights = template_data.get("normal_weights", {})
    if not isinstance(normal_weights, dict):
        raise TemplateStoreError("Template normal_weights must be an object")

    adult_weights = template_data.get("adult_weights", {})
    if not isinstance(adult_weights, dict):
        raise TemplateStoreError("Template adult_weights must be an object")

    template = RuleTemplate.from_dict(template_data)
    template.name = name
    template.is_builtin = False
    _validate_custom_template(template)
    return template


class TemplateStore:
    """规则模板存储

    管理内置模板和自定义模板，支持 CRUD 操作和模板切换。

    Validates: Requirements 18.1, 18.2, 18.3, 18.4, 18.5, 18.6
    """

    def __init__(self, storage_path: Optional[Path] = None):
        """初始化模板存储

        Args:
            storage_path: 存储路径，默认为 /data/dedup/templates.json
        """
        if storage_path is None:
            resolved, _used_fallback = resolve_file_with_data_fallback("/data/dedup/templates.json", fallback_name="dedup/templates.json")
            storage_path = resolved
        self._storage_path = storage_path
        self._custom_templates: Dict[str, RuleTemplate] = {}
        self._active_template_name: str = "default"
        self._loaded = False

    def _ensure_loaded(self) -> None:
        """确保数据已加载"""
        if not self._loaded:
            self._load()

    def _load(self) -> None:
        """从文件加载自定义模板和活动模板"""
        if self._storage_path.exists():
            try:
                with open(self._storage_path, "r", encoding="utf-8") as f:
                    data = json.load(f)

                if not isinstance(data, dict):
                    raise TemplateStoreError("Template file root must be an object")

                # 加载自定义模板
                custom_templates_data = data.get("custom_templates", {})
                if not isinstance(custom_templates_data, dict):
                    raise TemplateStoreError("Custom templates must be an object")

                for name, template_data in custom_templates_data.items():
                    try:
                        template = _load_custom_template_from_data(name, template_data)
                    except TemplateStoreError as e:
                        biz.warn(
                            "⚠️ 自定义模板格式异常：已跳过该模板。",
                            事件="custom_template_skipped",
                            模板名=name,
                            错误=str(e),
                        )
                        continue
                    self._custom_templates[name] = template

                # 加载活动模板名称
                self._active_template_name = data.get("active_template", "default")
                if not isinstance(self._active_template_name, str):
                    biz.warn(
                        "⚠️ 启用模板名格式异常：已回退到默认模板。",
                        事件="active_template_invalid_type",
                        模板名=self._active_template_name,
                    )
                    self._active_template_name = "default"

                # 验证活动模板存在
                if not self._template_exists(self._active_template_name):
                    biz.warn(
                        "⚠️ 启用模板不存在：已回退到默认模板。",
                        事件="active_template_not_found",
                        模板名=self._active_template_name,
                    )
                    self._active_template_name = "default"

                biz.ok(
                    "✅ 模板已加载",
                    事件="templates_loaded",
                    自定义数量=len(self._custom_templates),
                    当前模板=self._active_template_name,
                )
            except (json.JSONDecodeError, KeyError, TemplateStoreError) as e:
                biz.fail(
                    "❌ 模板加载失败：模板文件格式异常，将回退到默认模板。",
                    事件="templates_load_failed",
                    错误=str(e),
                )
                self._custom_templates = {}
                self._active_template_name = "default"
            except OSError as exc:
                biz.fail(
                    "❌ 模板加载失败：模板文件不可读取，请检查文件权限或存储路径后重试。",
                    事件="templates_load_io_failed",
                    错误=str(exc),
                )
                raise TemplateStoreError("Template data could not be loaded") from exc

        self._loaded = True

    def _save(self) -> None:
        """保存自定义模板和活动模板到文件"""
        data = {
            "custom_templates": {name: template.to_dict() for name, template in self._custom_templates.items()},
            "active_template": self._active_template_name,
        }

        try:
            self._storage_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self._storage_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except OSError as exc:
            raise TemplateStoreError("Template data could not be saved") from exc

        biz.ok(
            "✅ 模板已保存",
            事件="templates_saved",
            自定义数量=len(self._custom_templates),
            当前模板=self._active_template_name,
        )

    def _template_exists(self, name: str) -> bool:
        """检查模板是否存在"""
        return name in BUILTIN_TEMPLATES or name in self._custom_templates

    def get_all_templates(self) -> List[RuleTemplate]:
        """获取所有模板（内置 + 自定义）

        Returns:
            所有模板列表

        Validates: Requirement 18.2
        """
        self._ensure_loaded()

        templates = [_clone_template(template) for template in BUILTIN_TEMPLATES.values()]
        templates.extend(_clone_template(template) for template in self._custom_templates.values())
        return templates

    def get_template(self, name: str) -> Optional[RuleTemplate]:
        """获取指定模板

        Args:
            name: 模板名称

        Returns:
            模板对象，不存在返回 None
        """
        self._ensure_loaded()

        if name in BUILTIN_TEMPLATES:
            return _clone_template(BUILTIN_TEMPLATES[name])
        template = self._custom_templates.get(name)
        return _clone_template(template) if template is not None else None

    def create_template(self, template: RuleTemplate) -> RuleTemplate:
        """创建自定义模板

        Args:
            template: 模板对象

        Returns:
            创建的模板

        Raises:
            TemplateStoreError: 模板名称已存在或为内置模板名称

        Validates: Requirement 18.4
        """
        self._ensure_loaded()

        _validate_custom_template(template)

        if template.name in BUILTIN_TEMPLATES:
            raise TemplateStoreError(f"Cannot use builtin template name: {template.name}")

        if template.name in self._custom_templates:
            raise TemplateStoreError(f"Template already exists: {template.name}")

        # 确保自定义模板标记为非内置，并切断调用方对象所有权。
        stored_template = _clone_template(template)
        stored_template.is_builtin = False

        previous_templates = dict(self._custom_templates)
        self._custom_templates[stored_template.name] = stored_template
        try:
            self._save()
        except Exception:
            self._custom_templates = previous_templates
            raise

        biz.ok("✅ 模板已创建", 事件="template_created", 模板名=stored_template.name)
        return _clone_template(stored_template)

    def update_template(self, template: RuleTemplate) -> RuleTemplate:
        """更新自定义模板

        Args:
            template: 模板对象

        Returns:
            更新后的模板

        Raises:
            TemplateStoreError: 模板不存在或为内置模板
        """
        self._ensure_loaded()

        if template.name in BUILTIN_TEMPLATES:
            raise TemplateStoreError(f"Cannot update builtin template: {template.name}")

        if template.name not in self._custom_templates:
            raise TemplateStoreError(f"Template not found: {template.name}")

        _validate_custom_template(template)

        template.is_builtin = False
        previous_templates = dict(self._custom_templates)
        self._custom_templates[template.name] = template
        try:
            self._save()
        except Exception:
            self._custom_templates = previous_templates
            raise

        biz.ok("✅ 模板已更新", 事件="template_updated", 模板名=template.name)
        return template

    def delete_template(self, name: str) -> bool:
        """删除自定义模板

        Args:
            name: 模板名称

        Returns:
            是否删除成功

        Raises:
            TemplateStoreError: 尝试删除内置模板

        Validates: Requirement 18.5
        """
        self._ensure_loaded()

        if name in BUILTIN_TEMPLATES:
            raise TemplateStoreError(f"Cannot delete builtin template: {name}")

        if name not in self._custom_templates:
            return False

        previous_templates = dict(self._custom_templates)
        previous_active_template_name = self._active_template_name

        # 如果删除的是当前活动模板，切换到默认模板
        if self._active_template_name == name:
            self._active_template_name = "default"

        del self._custom_templates[name]
        try:
            self._save()
        except Exception:
            self._custom_templates = previous_templates
            self._active_template_name = previous_active_template_name
            raise

        biz.ok("✅ 模板已删除", 事件="template_deleted", 模板名=name)
        return True

    def get_active_template(self) -> RuleTemplate:
        """获取当前活动模板

        Returns:
            当前活动的模板
        """
        self._ensure_loaded()

        template = self._get_template_for_store(self._active_template_name)
        if template is None:
            # 回退到默认模板
            self._active_template_name = "default"
            template = BUILTIN_TEMPLATES["default"]
        return _clone_template(template)

    def get_active_template_name(self) -> str:
        """获取当前活动模板名称

        Returns:
            当前活动模板的名称
        """
        self._ensure_loaded()
        return self._active_template_name

    def _get_template_for_store(self, name: str) -> Optional[RuleTemplate]:
        if name in BUILTIN_TEMPLATES:
            return BUILTIN_TEMPLATES[name]
        return self._custom_templates.get(name)

    def set_active_template(self, name: str) -> RuleTemplate:
        """设置当前活动模板

        Args:
            name: 模板名称

        Returns:
            设置后的活动模板

        Raises:
            TemplateStoreError: 模板不存在

        Validates: Requirements 18.3, 18.6
        """
        self._ensure_loaded()

        if not self._template_exists(name):
            raise TemplateStoreError(f"Template not found: {name}")

        previous_active_template_name = self._active_template_name
        self._active_template_name = name
        try:
            self._save()
        except Exception:
            self._active_template_name = previous_active_template_name
            raise

        biz.ok("✅ 已切换当前模板", 事件="active_template_changed", 模板名=name)
        return self.get_active_template()

    def get_active_scoring_config(self) -> ScoringConfig:
        """获取当前活动模板的评分配置

        Returns:
            评分配置对象

        Validates: Requirement 18.6
        """
        return self.get_active_template().to_scoring_config()

    def is_builtin(self, name: str) -> bool:
        """检查模板是否为内置模板

        Args:
            name: 模板名称

        Returns:
            是否为内置模板
        """
        return name in BUILTIN_TEMPLATES


# ============================================================================
# 单例访问
# ============================================================================

_template_store: Optional[TemplateStore] = None


def get_template_store(storage_path: Optional[Path] = None) -> TemplateStore:
    """获取模板存储单例

    Args:
        storage_path: 存储路径（仅首次调用有效）

    Returns:
        模板存储实例
    """
    global _template_store
    if _template_store is None:
        _template_store = TemplateStore(storage_path)
    return _template_store


def reset_template_store() -> None:
    """重置模板存储单例（仅用于测试）"""
    global _template_store
    _template_store = None
