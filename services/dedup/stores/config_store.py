"""配置存储模块

提供配置的持久化存储和验证功能。

Validates: Requirements 6.1, 6.2, 6.3, 6.4, 6.5, 6.6
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import List, Literal, Optional

from core.data_paths import resolve_file_with_data_fallback
from services.dedup.models import DedupConfig, MonitorConfig, ScoringConfig

# 默认配置文件路径
#
# NOTE (tests):
# Property tests run in sandboxes where /tmp may already contain leftover
# config.json from previous runs, which can make the default config
# non-deterministic (e.g. clean_mode becomes "trash").
#
# To make default behaviour stable, the default lives under the mounted data
# volume (/data/dedup/config.json) unless the caller explicitly overrides via
# DEDUP_DATA_DIR or storage_path. When running from the project repo,
# resolve_file_with_data_fallback still redirects to a local /tmp sandbox.
DEFAULT_CONFIG_PATH = "/data/dedup/config.json"


def get_default_config_path() -> Path:
    configured_dir = str(os.getenv("DEDUP_DATA_DIR", "") or "").strip()
    raw_path = Path(configured_dir) / "config.json" if configured_dir else Path(DEFAULT_CONFIG_PATH)
    resolved, _used_fallback = resolve_file_with_data_fallback(raw_path, fallback_name="dedup/config.json")
    return resolved


class ConfigValidationError(Exception):
    """配置验证错误"""

    pass


def _clone_config(config: DedupConfig) -> DedupConfig:
    return DedupConfig.from_json(config.to_json())


class ConfigStore:
    """配置存储

    功能：
    - 配置的持久化存储
    - 配置验证
    - 默认配置管理
    """

    # 有效的清理模式
    VALID_CLEAN_MODES: List[str] = ["move", "trash", "delete"]

    # 有效的监控策略
    VALID_MONITOR_STRATEGIES: List[str] = ["notify", "merge", "keep_best", "pending"]

    def __init__(self, storage_path: Optional[str] = None):
        """初始化配置存储

        Args:
            storage_path: 配置文件路径；为空时仅使用内存默认配置
        """
        self._storage_path = Path(storage_path) if storage_path else None
        self._config: Optional[DedupConfig] = None
        self._loaded = False

    @staticmethod
    def _default_config() -> DedupConfig:
        return DedupConfig()

    async def get_config(self) -> DedupConfig:
        """获取配置

        Returns:
            当前配置
        """
        if not self._loaded:
            await self._load_config()
        return _clone_config(self._config or self._default_config())

    async def save_config(self, config: DedupConfig) -> None:
        """保存配置

        Args:
            config: 要保存的配置

        Raises:
            ConfigValidationError: 配置验证失败
        """
        # 验证配置
        self.validate_config(config)

        if self._storage_path:
            await self._save_to_file(config)

        # 持久化成功后再提交内存状态，避免写盘失败造成内存/磁盘分裂。
        self._config = _clone_config(config)
        self._loaded = True

    def validate_config(self, config: DedupConfig) -> None:
        """验证配置

        Args:
            config: 要验证的配置

        Raises:
            ConfigValidationError: 配置验证失败
        """
        errors = []

        # 验证清理模式
        if config.clean_mode not in self.VALID_CLEAN_MODES:
            errors.append(f"无效的清理模式: {config.clean_mode}")

        # 验证清理目标目录
        if config.clean_mode == "move" and not config.clean_target_dir:
            errors.append("移动模式需要指定目标目录")
        if config.clean_mode == "move" and config.clean_target_dir:
            try:
                int(str(config.clean_target_dir).strip())
            except (TypeError, ValueError):
                errors.append("clean_target_dir 必须是目录 cid（整数）")

        # 验证监控策略
        if config.monitor_config.strategy not in self.VALID_MONITOR_STRATEGIES:
            errors.append(f"无效的监控策略: {config.monitor_config.strategy}")

        # 验证评分阈值
        if not 0 <= config.monitor_config.score_threshold <= 1:
            errors.append("评分阈值必须在 0-1 之间")

        # 验证评分权重
        self._validate_scoring_config(config.scoring_config, errors)

        if errors:
            raise ConfigValidationError("; ".join(errors))

    def _validate_scoring_config(
        self,
        config: ScoringConfig,
        errors: List[str],
    ) -> None:
        """验证评分配置"""
        # 验证正常影视权重总和
        normal = config.normal_weights
        normal_total = normal.resolution + normal.codec + normal.source + normal.hdr + normal.audio + normal.release_group
        if normal_total != 100:
            errors.append(f"正常影视权重总和应为 100，当前为 {normal_total}")

        # 验证成人影视权重总和
        adult = config.adult_weights
        adult_total = adult.subtitle + adult.mosaic + adult.resolution + adult.source + adult.studio + adult.special_tags
        if adult_total != 100:
            errors.append(f"成人影视权重总和应为 100，当前为 {adult_total}")

    async def _load_config(self) -> None:
        """从文件加载配置"""
        self._loaded = True

        if self._storage_path is None or not self._storage_path.exists():
            self._config = self._default_config()
            return

        try:
            content = await asyncio.to_thread(self._storage_path.read_text, encoding="utf-8")
            data = json.loads(content)
            if isinstance(data, dict):
                scoring_config = data.get("scoring_config")
                if isinstance(scoring_config, dict) and not isinstance(scoring_config.get("normal_weights", {}), dict):
                    data = dict(data)
                    data["scoring_config"] = dict(scoring_config)
                    data["scoring_config"]["normal_weights"] = {}
                    scoring_config = data["scoring_config"]
                if isinstance(scoring_config, dict) and not isinstance(scoring_config.get("adult_weights", {}), dict):
                    data = dict(data)
                    data["scoring_config"] = dict(scoring_config)
                    data["scoring_config"]["adult_weights"] = {}
                monitor_config = data.get("monitor_config")
                if monitor_config is not None and not isinstance(monitor_config, dict):
                    data = dict(data)
                    data["monitor_config"] = {}
            config = DedupConfig.from_dict(data)
            if not isinstance(config.adult_dirs, list):
                raise ConfigValidationError("adult_dirs must be a list")
            self._config = _clone_config(config)
        except Exception:
            self._config = self._default_config()

    async def _save_to_file(self, config: DedupConfig) -> None:
        """保存配置到文件"""
        if self._storage_path is None:
            return
        # 确保目录存在
        self._storage_path.parent.mkdir(parents=True, exist_ok=True)

        # 写入文件
        content = config.to_json()
        await asyncio.to_thread(self._atomic_write_text, self._storage_path, content)

    async def reset_to_default(self) -> DedupConfig:
        """重置为默认配置

        Returns:
            默认配置
        """
        default_config = DedupConfig()
        if self._storage_path:
            await self._save_to_file(default_config)
        self._config = _clone_config(default_config)
        self._loaded = True
        return _clone_config(default_config)

    async def update_adult_dirs(self, dirs: List[str]) -> None:
        """更新成人目录列表"""
        config = await self.get_config()
        config.adult_dirs = dirs
        await self.save_config(config)

    async def update_clean_mode(
        self,
        mode: Literal["move", "trash", "delete"],
        target_dir: Optional[str] = None,
    ) -> None:
        """更新清理模式"""
        config = await self.get_config()
        config.clean_mode = mode
        if target_dir:
            config.clean_target_dir = target_dir
        await self.save_config(config)

    async def update_monitor_config(self, monitor_config: MonitorConfig) -> None:
        """更新监控配置"""
        config = await self.get_config()
        config.monitor_config = monitor_config
        await self.save_config(config)

    async def update_scoring_config(self, scoring_config: ScoringConfig) -> None:
        """更新评分配置"""
        config = await self.get_config()
        config.scoring_config = scoring_config
        await self.save_config(config)

    def clear_cache(self) -> None:
        """清除缓存，强制下次重新加载"""
        self._loaded = False
        self._config = None

    # ========== KV 存储接口（用于白名单等扩展数据）==========

    def _get_kv_path(self, key: str) -> Path:
        """获取 KV 存储文件路径"""
        # 将 key 转换为安全的文件名
        safe_key = key.replace(":", "_").replace("/", "_")
        base = self._storage_path.parent if self._storage_path is not None else get_default_config_path().parent
        return base / f"{safe_key}.json"

    async def get_raw(self, key: str) -> Optional[str]:
        """获取原始 KV 数据

        Args:
            key: 存储键

        Returns:
            原始 JSON 字符串，不存在返回 None
        """
        kv_path = self._get_kv_path(key)
        if not kv_path.exists():
            return None

        try:
            return await asyncio.to_thread(kv_path.read_text, encoding="utf-8")
        except Exception:
            return None

    async def set_raw(self, key: str, value: str) -> None:
        """设置原始 KV 数据

        Args:
            key: 存储键
            value: 原始 JSON 字符串
        """
        kv_path = self._get_kv_path(key)

        # 确保目录存在
        kv_path.parent.mkdir(parents=True, exist_ok=True)

        # 写入文件
        await asyncio.to_thread(self._atomic_write_text, kv_path, value)

    @staticmethod
    def _atomic_write_text(path: Path, content: str) -> None:
        tmp_path = path.with_name(f".{path.name}.tmp")
        with tmp_path.open("w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        tmp_path.replace(path)

    # ========== 类型化 KV 接口（dict 友好, 给 IngestMonitor / DedupScheduler 等子系统使用） ==========

    async def get_json(self, key: str) -> Optional[dict]:
        """读取 KV 中的 JSON 对象。

        Args:
            key: 存储键

        Returns:
            解析后的 dict; 不存在或解析失败时返回 None。
        """
        raw = await self.get_raw(key)
        if raw is None:
            return None
        try:
            value = json.loads(raw)
        except (TypeError, ValueError):
            return None
        if not isinstance(value, dict):
            return None
        return value

    async def set_json(self, key: str, value: dict) -> None:
        """写入 KV 中的 JSON 对象。

        Args:
            key: 存储键
            value: 任意可 JSON 序列化的字典
        """
        await self.set_raw(key, json.dumps(value, ensure_ascii=False))


# 全局单例
_config_store: Optional[ConfigStore] = None


def get_config_store(storage_path: Optional[str] = None) -> ConfigStore:
    """获取配置存储单例"""
    global _config_store
    if _config_store is None:
        _config_store = ConfigStore(storage_path or str(get_default_config_path()))
    return _config_store
