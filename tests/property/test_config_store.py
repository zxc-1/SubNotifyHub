"""属性测试 - 配置管理

Property 23: 配置响应完整性
Property 24: 配置持久化 Round-Trip
Validates: Requirements 6.1, 6.2
"""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, strategies as st, settings

from services.dedup.models import (
    DedupConfig,
    ScoringConfig,
    MonitorConfig,
    NormalScoringWeights,
    AdultScoringWeights,
)
from services.dedup.stores.config_store import (
    ConfigStore,
    ConfigValidationError,
    get_config_store,
)


# ============================================================================
# Property 23: 配置响应完整性
# ============================================================================

class TestConfigCompleteness:
    """配置响应完整性测试"""
    
    def test_config_has_all_fields(self):
        """
        **Validates: Requirements 6.1**
        
        Property 23: 配置应包含所有必要字段
        """
        async def _test():
            store = ConfigStore()
            
            config = await store.get_config()
            
            assert isinstance(config, DedupConfig)
            assert hasattr(config, "adult_dirs")
            assert hasattr(config, "scoring_config")
            assert hasattr(config, "clean_mode")
            assert hasattr(config, "clean_target_dir")
            assert hasattr(config, "monitor_config")
        
        asyncio.run(_test())

    def test_default_config_values(self):
        """默认配置值正确"""
        async def _test():
            store = ConfigStore()
            
            config = await store.get_config()
            
            assert config.clean_mode == "move"
            assert config.clean_target_dir == "/待清理"
            assert len(config.adult_dirs) > 0
        
        asyncio.run(_test())
    
    def test_scoring_config_completeness(self):
        """评分配置完整性"""
        async def _test():
            store = ConfigStore()
            
            config = await store.get_config()
            scoring = config.scoring_config
            
            assert hasattr(scoring, "normal_weights")
            assert hasattr(scoring, "adult_weights")
            
            # 正常影视权重
            normal = scoring.normal_weights
            assert hasattr(normal, "resolution")
            assert hasattr(normal, "codec")
            assert hasattr(normal, "source")
            assert hasattr(normal, "hdr")
            assert hasattr(normal, "audio")
            assert hasattr(normal, "release_group")
            
            # 成人影视权重
            adult = scoring.adult_weights
            assert hasattr(adult, "subtitle")
            assert hasattr(adult, "mosaic")
            assert hasattr(adult, "resolution")
            assert hasattr(adult, "source")
            assert hasattr(adult, "studio")
            assert hasattr(adult, "special_tags")
        
        asyncio.run(_test())
    
    def test_monitor_config_completeness(self):
        """监控配置完整性"""
        async def _test():
            store = ConfigStore()
            
            config = await store.get_config()
            monitor = config.monitor_config
            
            assert hasattr(monitor, "enabled")
            assert hasattr(monitor, "strategy")
            assert hasattr(monitor, "score_threshold")
        
        asyncio.run(_test())


# ============================================================================
# Property 24: 配置持久化 Round-Trip
# ============================================================================

class TestConfigPersistence:
    """配置持久化 Round-Trip 测试"""
    
    def test_config_save_and_load(self):
        """
        **Validates: Requirements 6.2**
        
        Property 24: 配置保存后应能正确加载
        """
        async def _test():
            with tempfile.TemporaryDirectory() as tmpdir:
                config_path = Path(tmpdir) / "config.json"
                store = ConfigStore(str(config_path))
                
                # 创建自定义配置
                config = DedupConfig(
                    adult_dirs=["/custom/adult"],
                    clean_mode="trash",
                    clean_target_dir="/custom/trash",
                )
                
                # 保存配置
                await store.save_config(config)
                
                # 清除缓存并重新加载
                store.clear_cache()
                loaded = await store.get_config()
                
                assert loaded.adult_dirs == ["/custom/adult"]
                assert loaded.clean_mode == "trash"
                assert loaded.clean_target_dir == "/custom/trash"
        
        asyncio.run(_test())
    
    def test_config_round_trip_with_scoring(self):
        """评分配置 Round-Trip"""
        async def _test():
            with tempfile.TemporaryDirectory() as tmpdir:
                config_path = Path(tmpdir) / "config.json"
                store = ConfigStore(str(config_path))
                
                # 创建自定义评分配置
                scoring = ScoringConfig(
                    normal_weights=NormalScoringWeights(
                        resolution=35,
                        codec=20,
                        source=20,
                        hdr=10,
                        audio=10,
                        release_group=5,
                    ),
                )
                config = DedupConfig(scoring_config=scoring)
                
                await store.save_config(config)
                store.clear_cache()
                loaded = await store.get_config()
                
                assert loaded.scoring_config.normal_weights.resolution == 35
                assert loaded.scoring_config.normal_weights.release_group == 5
        
        asyncio.run(_test())
    
    def test_config_round_trip_with_monitor(self):
        """监控配置 Round-Trip"""
        async def _test():
            with tempfile.TemporaryDirectory() as tmpdir:
                config_path = Path(tmpdir) / "config.json"
                store = ConfigStore(str(config_path))
                
                monitor = MonitorConfig(
                    enabled=True,
                    strategy="merge",
                    score_threshold=0.9,
                )
                config = DedupConfig(monitor_config=monitor)
                
                await store.save_config(config)
                store.clear_cache()
                loaded = await store.get_config()
                
                assert loaded.monitor_config.enabled is True
                assert loaded.monitor_config.strategy == "merge"
                assert loaded.monitor_config.score_threshold == 0.9
        
        asyncio.run(_test())


# ============================================================================
# 配置验证测试
# ============================================================================

class TestConfigValidation:
    """配置验证测试"""
    
    def test_invalid_clean_mode_rejected(self):
        """无效的清理模式应被拒绝"""
        async def _test():
            store = ConfigStore()
            
            config = DedupConfig()
            config.clean_mode = "invalid"
            
            with pytest.raises(ConfigValidationError):
                await store.save_config(config)
        
        asyncio.run(_test())
    
    def test_invalid_monitor_strategy_rejected(self):
        """无效的监控策略应被拒绝"""
        async def _test():
            store = ConfigStore()
            
            config = DedupConfig()
            config.monitor_config.strategy = "invalid"
            
            with pytest.raises(ConfigValidationError):
                await store.save_config(config)
        
        asyncio.run(_test())
    
    def test_invalid_score_threshold_rejected(self):
        """无效的评分阈值应被拒绝"""
        async def _test():
            store = ConfigStore()
            
            config = DedupConfig()
            config.monitor_config.score_threshold = 1.5
            
            with pytest.raises(ConfigValidationError):
                await store.save_config(config)
        
        asyncio.run(_test())
    
    def test_invalid_normal_weights_rejected(self):
        """无效的正常影视权重应被拒绝"""
        async def _test():
            store = ConfigStore()
            
            config = DedupConfig()
            config.scoring_config.normal_weights.resolution = 50  # 总和超过 100
            
            with pytest.raises(ConfigValidationError):
                await store.save_config(config)
        
        asyncio.run(_test())
    
    @given(st.sampled_from(["move", "trash", "delete"]))
    @settings(max_examples=10)
    def test_valid_clean_modes_accepted(self, mode: str):
        """有效的清理模式应被接受"""
        async def _test():
            store = ConfigStore()
            
            config = DedupConfig(clean_mode=mode)
            
            # 不应抛出异常
            store.validate_config(config)
        
        asyncio.run(_test())
    
    @given(st.sampled_from(["notify", "merge", "keep_best", "pending"]))
    @settings(max_examples=10)
    def test_valid_monitor_strategies_accepted(self, strategy: str):
        """有效的监控策略应被接受"""
        async def _test():
            store = ConfigStore()
            
            config = DedupConfig()
            config.monitor_config.strategy = strategy
            
            store.validate_config(config)
        
        asyncio.run(_test())


# ============================================================================
# 辅助方法测试
# ============================================================================

class TestHelperMethods:
    """辅助方法测试"""
    
    def test_reset_to_default(self):
        """重置为默认配置"""
        async def _test():
            store = ConfigStore()
            
            # 修改配置
            config = DedupConfig(clean_mode="delete")
            await store.save_config(config)
            
            # 重置
            default = await store.reset_to_default()
            
            assert default.clean_mode == "move"
        
        asyncio.run(_test())
    
    def test_update_adult_dirs(self):
        """更新成人目录列表"""
        async def _test():
            store = ConfigStore()
            
            await store.update_adult_dirs(["/new/adult"])
            
            config = await store.get_config()
            assert config.adult_dirs == ["/new/adult"]
        
        asyncio.run(_test())
    
    def test_update_clean_mode(self):
        """更新清理模式"""
        async def _test():
            store = ConfigStore()
            
            await store.update_clean_mode("trash")
            
            config = await store.get_config()
            assert config.clean_mode == "trash"
        
        asyncio.run(_test())
    
    def test_update_monitor_config(self):
        """更新监控配置"""
        async def _test():
            store = ConfigStore()
            
            monitor = MonitorConfig(enabled=True)
            await store.update_monitor_config(monitor)
            
            config = await store.get_config()
            assert config.monitor_config.enabled is True
        
        asyncio.run(_test())
    
    def test_clear_cache(self):
        """清除缓存"""
        async def _test():
            store = ConfigStore()
            
            # 加载配置
            await store.get_config()
            assert store._loaded is True
            
            # 清除缓存
            store.clear_cache()
            
            assert store._loaded is False
            assert store._config is None
        
        asyncio.run(_test())


# ============================================================================
# 全局单例测试
# ============================================================================

class TestGlobalSingleton:
    """全局单例测试"""
    
    def test_get_config_store_returns_instance(self):
        """get_config_store 应返回实例"""
        store1 = get_config_store()
        store2 = get_config_store()
        
        assert isinstance(store1, ConfigStore)
        assert isinstance(store2, ConfigStore)
