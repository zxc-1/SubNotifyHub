"""规则模板存储属性测试

测试规则模板的 CRUD 操作、权重有效性、模板切换等功能。

Validates: Requirements 18.1, 18.5, 18.6
"""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path
from typing import Any, Dict

import pytest
from hypothesis import given, settings, strategies as st

from services.dedup.stores.template_store import (
    RuleTemplate,
    TemplateStore,
    TemplateStoreError,
    BUILTIN_TEMPLATES,
    reset_template_store,
)
from services.dedup.models.scoring import (
    NormalScoringWeights,
    AdultScoringWeights,
)


# ============================================================================
# 测试辅助
# ============================================================================

def run_async(coro):
    """运行异步协程"""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


# 生成有效的权重值（0-100）
valid_weight = st.integers(min_value=0, max_value=100)

# 生成有效的模板名称（非内置名称）
valid_template_name = st.text(
    alphabet=st.sampled_from("abcdefghijklmnopqrstuvwxyz0123456789_"),
    min_size=1,
    max_size=20,
).filter(lambda x: x not in BUILTIN_TEMPLATES and x.strip() != "")


# 生成 NormalScoringWeights
@st.composite
def normal_weights_strategy(draw):
    return NormalScoringWeights(
        resolution=draw(valid_weight),
        codec=draw(valid_weight),
        source=draw(valid_weight),
        hdr=draw(valid_weight),
        audio=draw(valid_weight),
        release_group=draw(valid_weight),
    )


# 生成 AdultScoringWeights
@st.composite
def adult_weights_strategy(draw):
    return AdultScoringWeights(
        subtitle=draw(valid_weight),
        mosaic=draw(valid_weight),
        resolution=draw(valid_weight),
        source=draw(valid_weight),
        studio=draw(valid_weight),
        special_tags=draw(valid_weight),
    )


# 生成自定义模板
@st.composite
def custom_template_strategy(draw):
    name = draw(valid_template_name)
    return RuleTemplate(
        name=name,
        display_name=f"Custom {name}",
        description=f"Custom template {name}",
        is_builtin=False,
        normal_weights=draw(normal_weights_strategy()),
        adult_weights=draw(adult_weights_strategy()),
    )


# ============================================================================
# Property 41: 规则模板权重有效性
# ============================================================================

class TestProperty41TemplateWeightsValidity:
    """Property 41: 规则模板权重有效性
    
    Validates: Requirement 18.1
    """
    
    @given(normal_weights=normal_weights_strategy())
    @settings(max_examples=100)
    def test_normal_weights_serialization_roundtrip(
        self, normal_weights: NormalScoringWeights
    ):
        """测试正常影视权重序列化往返
        
        **Validates: Requirement 18.1**
        """
        # 序列化
        data = normal_weights.to_dict()
        
        # 反序列化
        restored = NormalScoringWeights.from_dict(data)
        
        # 验证所有字段一致
        assert restored.resolution == normal_weights.resolution
        assert restored.codec == normal_weights.codec
        assert restored.source == normal_weights.source
        assert restored.hdr == normal_weights.hdr
        assert restored.audio == normal_weights.audio
        assert restored.release_group == normal_weights.release_group
    
    @given(adult_weights=adult_weights_strategy())
    @settings(max_examples=100)
    def test_adult_weights_serialization_roundtrip(
        self, adult_weights: AdultScoringWeights
    ):
        """测试成人影视权重序列化往返
        
        **Validates: Requirement 18.1**
        """
        # 序列化
        data = adult_weights.to_dict()
        
        # 反序列化
        restored = AdultScoringWeights.from_dict(data)
        
        # 验证所有字段一致
        assert restored.subtitle == adult_weights.subtitle
        assert restored.mosaic == adult_weights.mosaic
        assert restored.resolution == adult_weights.resolution
        assert restored.source == adult_weights.source
        assert restored.studio == adult_weights.studio
        assert restored.special_tags == adult_weights.special_tags
    
    @given(template=custom_template_strategy())
    @settings(max_examples=100)
    def test_template_serialization_roundtrip(self, template: RuleTemplate):
        """测试模板序列化往返
        
        **Validates: Requirement 18.1**
        """
        # 序列化
        data = template.to_dict()
        
        # 反序列化
        restored = RuleTemplate.from_dict(data)
        
        # 验证基本字段
        assert restored.name == template.name
        assert restored.display_name == template.display_name
        assert restored.description == template.description
        assert restored.is_builtin == template.is_builtin
        
        # 验证权重
        assert restored.normal_weights.resolution == template.normal_weights.resolution
        assert restored.adult_weights.subtitle == template.adult_weights.subtitle
    
    def test_builtin_templates_have_valid_weights(self):
        """测试内置模板权重有效
        
        **Validates: Requirement 18.1**
        """
        for name, template in BUILTIN_TEMPLATES.items():
            # 验证是内置模板
            assert template.is_builtin is True
            
            # 验证正常影视权重在有效范围
            nw = template.normal_weights
            assert 0 <= nw.resolution <= 100
            assert 0 <= nw.codec <= 100
            assert 0 <= nw.source <= 100
            assert 0 <= nw.hdr <= 100
            assert 0 <= nw.audio <= 100
            assert 0 <= nw.release_group <= 100
            
            # 验证成人影视权重在有效范围
            aw = template.adult_weights
            assert 0 <= aw.subtitle <= 100
            assert 0 <= aw.mosaic <= 100
            assert 0 <= aw.resolution <= 100
            assert 0 <= aw.source <= 100
            assert 0 <= aw.studio <= 100
            assert 0 <= aw.special_tags <= 100


# ============================================================================
# Property 42: 规则模板切换生效性
# ============================================================================

class TestProperty42TemplateSwitching:
    """Property 42: 规则模板切换生效性
    
    Validates: Requirements 18.3, 18.6
    """
    
    @given(template=custom_template_strategy())
    @settings(max_examples=50)
    def test_template_switch_takes_effect(self, template: RuleTemplate):
        """测试模板切换立即生效
        
        **Validates: Requirements 18.3, 18.6**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            storage_path = Path(tmpdir) / "templates.json"
            store = TemplateStore(storage_path)
            
            # 创建自定义模板
            store.create_template(template)
            
            # 切换到自定义模板
            active = store.set_active_template(template.name)
            
            # 验证切换生效
            assert store.get_active_template_name() == template.name
            assert active.name == template.name
            
            # 验证评分配置使用新权重
            config = store.get_active_scoring_config()
            assert config.normal_weights.resolution == template.normal_weights.resolution
            assert config.adult_weights.subtitle == template.adult_weights.subtitle
    
    def test_switch_to_builtin_templates(self):
        """测试切换到内置模板
        
        **Validates: Requirements 18.3, 18.6**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            storage_path = Path(tmpdir) / "templates.json"
            store = TemplateStore(storage_path)
            
            for name in BUILTIN_TEMPLATES:
                # 切换到内置模板
                active = store.set_active_template(name)
                
                # 验证切换生效
                assert store.get_active_template_name() == name
                assert active.name == name
                assert active.is_builtin is True
    
    def test_switch_to_nonexistent_template_fails(self):
        """测试切换到不存在的模板失败
        
        **Validates: Requirement 18.3**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            storage_path = Path(tmpdir) / "templates.json"
            store = TemplateStore(storage_path)
            
            with pytest.raises(TemplateStoreError):
                store.set_active_template("nonexistent_template")
    
    @given(template=custom_template_strategy())
    @settings(max_examples=30)
    def test_template_persistence_after_switch(self, template: RuleTemplate):
        """测试模板切换后持久化
        
        **Validates: Requirement 18.6**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            storage_path = Path(tmpdir) / "templates.json"
            
            # 第一个实例：创建并切换模板
            store1 = TemplateStore(storage_path)
            store1.create_template(template)
            store1.set_active_template(template.name)
            
            # 第二个实例：验证持久化
            store2 = TemplateStore(storage_path)
            
            assert store2.get_active_template_name() == template.name
            active = store2.get_active_template()
            assert active.name == template.name
            assert active.normal_weights.resolution == template.normal_weights.resolution


# ============================================================================
# Property 43: 内置模板不可删除
# ============================================================================

class TestProperty43BuiltinTemplatesProtection:
    """Property 43: 内置模板不可删除
    
    Validates: Requirement 18.5
    """
    
    def test_cannot_delete_builtin_templates(self):
        """测试无法删除内置模板
        
        **Validates: Requirement 18.5**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            storage_path = Path(tmpdir) / "templates.json"
            store = TemplateStore(storage_path)
            
            for name in BUILTIN_TEMPLATES:
                with pytest.raises(TemplateStoreError) as exc_info:
                    store.delete_template(name)
                
                assert "builtin" in str(exc_info.value).lower()
    
    def test_cannot_update_builtin_templates(self):
        """测试无法更新内置模板
        
        **Validates: Requirement 18.5**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            storage_path = Path(tmpdir) / "templates.json"
            store = TemplateStore(storage_path)
            
            for name in BUILTIN_TEMPLATES:
                modified = RuleTemplate(
                    name=name,
                    display_name="Modified",
                    description="Modified description",
                    is_builtin=True,
                    normal_weights=NormalScoringWeights(resolution=99),
                )
                
                with pytest.raises(TemplateStoreError) as exc_info:
                    store.update_template(modified)
                
                assert "builtin" in str(exc_info.value).lower()
    
    def test_cannot_create_template_with_builtin_name(self):
        """测试无法创建与内置模板同名的模板
        
        **Validates: Requirement 18.5**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            storage_path = Path(tmpdir) / "templates.json"
            store = TemplateStore(storage_path)
            
            for name in BUILTIN_TEMPLATES:
                template = RuleTemplate(
                    name=name,
                    display_name="Fake builtin",
                    description="Trying to override builtin",
                    is_builtin=False,
                )
                
                with pytest.raises(TemplateStoreError) as exc_info:
                    store.create_template(template)
                
                assert "builtin" in str(exc_info.value).lower()
    
    @given(template=custom_template_strategy())
    @settings(max_examples=50)
    def test_can_delete_custom_templates(self, template: RuleTemplate):
        """测试可以删除自定义模板
        
        **Validates: Requirement 18.5**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            storage_path = Path(tmpdir) / "templates.json"
            store = TemplateStore(storage_path)
            
            # 创建自定义模板
            store.create_template(template)
            assert store.get_template(template.name) is not None
            
            # 删除自定义模板
            result = store.delete_template(template.name)
            assert result is True
            assert store.get_template(template.name) is None
    
    def test_builtin_templates_always_available(self):
        """测试内置模板始终可用
        
        **Validates: Requirement 18.1**
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            storage_path = Path(tmpdir) / "templates.json"
            store = TemplateStore(storage_path)
            
            all_templates = store.get_all_templates()
            template_names = {t.name for t in all_templates}
            
            # 验证所有内置模板都存在
            for name in BUILTIN_TEMPLATES:
                assert name in template_names
                
                template = store.get_template(name)
                assert template is not None
                assert template.is_builtin is True
                assert store.is_builtin(name) is True


# ============================================================================
# 额外测试：模板 CRUD 操作
# ============================================================================

class TestTemplateCRUDOperations:
    """测试模板 CRUD 操作"""
    
    @given(template=custom_template_strategy())
    @settings(max_examples=50)
    def test_create_and_get_template(self, template: RuleTemplate):
        """测试创建和获取模板"""
        with tempfile.TemporaryDirectory() as tmpdir:
            storage_path = Path(tmpdir) / "templates.json"
            store = TemplateStore(storage_path)
            
            # 创建模板
            created = store.create_template(template)
            assert created.name == template.name
            assert created.is_builtin is False
            
            # 获取模板
            retrieved = store.get_template(template.name)
            assert retrieved is not None
            assert retrieved.name == template.name
    
    @given(template=custom_template_strategy())
    @settings(max_examples=30)
    def test_cannot_create_duplicate_template(self, template: RuleTemplate):
        """测试无法创建重复模板"""
        with tempfile.TemporaryDirectory() as tmpdir:
            storage_path = Path(tmpdir) / "templates.json"
            store = TemplateStore(storage_path)
            
            # 第一次创建成功
            store.create_template(template)
            
            # 第二次创建失败
            with pytest.raises(TemplateStoreError):
                store.create_template(template)
    
    @given(template=custom_template_strategy())
    @settings(max_examples=30)
    def test_update_custom_template(self, template: RuleTemplate):
        """测试更新自定义模板"""
        with tempfile.TemporaryDirectory() as tmpdir:
            storage_path = Path(tmpdir) / "templates.json"
            store = TemplateStore(storage_path)
            
            # 创建模板
            store.create_template(template)
            
            # 更新模板
            template.display_name = "Updated Name"
            template.normal_weights.resolution = 99
            updated = store.update_template(template)
            
            assert updated.display_name == "Updated Name"
            assert updated.normal_weights.resolution == 99
            
            # 验证更新持久化
            retrieved = store.get_template(template.name)
            assert retrieved.display_name == "Updated Name"
    
    def test_delete_active_template_switches_to_default(self):
        """测试删除活动模板后切换到默认模板"""
        with tempfile.TemporaryDirectory() as tmpdir:
            storage_path = Path(tmpdir) / "templates.json"
            store = TemplateStore(storage_path)
            
            # 创建并激活自定义模板
            template = RuleTemplate(
                name="my_custom",
                display_name="My Custom",
                description="Test template",
            )
            store.create_template(template)
            store.set_active_template("my_custom")
            assert store.get_active_template_name() == "my_custom"
            
            # 删除活动模板
            store.delete_template("my_custom")
            
            # 验证切换到默认模板
            assert store.get_active_template_name() == "default"
    
    def test_get_all_templates_includes_custom(self):
        """测试获取所有模板包含自定义模板"""
        with tempfile.TemporaryDirectory() as tmpdir:
            storage_path = Path(tmpdir) / "templates.json"
            store = TemplateStore(storage_path)
            
            # 创建自定义模板
            custom = RuleTemplate(
                name="my_custom",
                display_name="My Custom",
                description="Test template",
            )
            store.create_template(custom)
            
            # 获取所有模板
            all_templates = store.get_all_templates()
            names = {t.name for t in all_templates}
            
            # 验证包含内置和自定义模板
            assert "default" in names
            assert "quality_first" in names
            assert "my_custom" in names
            assert len(all_templates) == len(BUILTIN_TEMPLATES) + 1
