"""白名单管理服务

实现文件/目录白名单管理功能：
- 添加/移除文件或目录到白名单
- 检查文件是否受保护
- 分离受保护和未保护的文件
- 持久化到 KV Store
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import List, Optional, Tuple, TYPE_CHECKING

from ..models import MediaFile, WhitelistItem, WhitelistData

if TYPE_CHECKING:
    from ..stores import ConfigStore


# 白名单存储键
WHITELIST_KEY = "dedup:whitelist"


class WhitelistManager:
    """白名单管理器
    
    管理文件和目录的白名单，保护特定文件不被清理操作影响。
    """
    
    def __init__(self, config_store: Optional["ConfigStore"] = None) -> None:
        """初始化白名单管理器
        
        Args:
            config_store: 配置存储，用于持久化白名单数据
        """
        self._config_store = config_store
        self._data: Optional[WhitelistData] = None
    
    async def _load_data(self) -> WhitelistData:
        """加载白名单数据"""
        if self._data is not None:
            return self._data
        
        if self._config_store is not None:
            try:
                raw = await self._config_store.get_raw(WHITELIST_KEY)
                if raw:
                    self._data = WhitelistData.from_json(raw)
                    return self._data
            except Exception:
                pass
        
        self._data = WhitelistData()
        return self._data
    
    async def _save_data(self) -> None:
        """保存白名单数据"""
        if self._data is None:
            return
        
        if self._config_store is not None:
            try:
                await self._config_store.set_raw(WHITELIST_KEY, self._data.to_json())
            except Exception:
                pass
    
    async def add_file(
        self,
        file_id: str,
        path: str,
        reason: Optional[str] = None,
    ) -> WhitelistItem:
        """添加文件到白名单
        
        Args:
            file_id: 文件 ID
            path: 文件路径
            reason: 添加原因
            
        Returns:
            创建的白名单条目
        """
        data = await self._load_data()
        
        # 检查是否已存在
        for item in data.items:
            if item.item_type == "file" and item.path == path:
                return item
        
        item = WhitelistItem(
            item_id=str(uuid.uuid4()),
            item_type="file",
            path=path,
            reason=reason or "",
            added_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            added_by="user",
        )
        
        data.add_item(item)
        await self._save_data()
        
        return item
    
    async def add_directory(
        self,
        path: str,
        reason: Optional[str] = None,
    ) -> WhitelistItem:
        """添加目录到白名单
        
        Args:
            path: 目录路径
            reason: 添加原因
            
        Returns:
            创建的白名单条目
        """
        data = await self._load_data()
        
        # 标准化路径（确保以 / 结尾）
        normalized_path = path.rstrip("/") + "/"
        
        # 检查是否已存在
        for item in data.items:
            if item.item_type == "directory" and item.path == normalized_path:
                return item
        
        item = WhitelistItem(
            item_id=str(uuid.uuid4()),
            item_type="directory",
            path=normalized_path,
            reason=reason or "",
            added_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            added_by="user",
        )
        
        data.add_item(item)
        await self._save_data()
        
        return item
    
    async def remove(self, item_id: str) -> bool:
        """从白名单移除
        
        Args:
            item_id: 白名单条目 ID
            
        Returns:
            是否成功移除
        """
        data = await self._load_data()
        
        result = data.remove_item(item_id)
        if result:
            await self._save_data()
        
        return result
    
    async def list_all(self) -> WhitelistData:
        """获取白名单列表
        
        Returns:
            白名单数据
        """
        return await self._load_data()
    
    async def get_item(self, item_id: str) -> Optional[WhitelistItem]:
        """获取白名单条目
        
        Args:
            item_id: 条目 ID
            
        Returns:
            白名单条目，不存在则返回 None
        """
        data = await self._load_data()
        return data.get_item(item_id)
    
    async def is_protected(self, file: MediaFile) -> bool:
        """检查文件是否受保护
        
        Args:
            file: 媒体文件
            
        Returns:
            是否受保护
        """
        data = await self._load_data()
        return data.is_protected(file.path)
    
    async def is_path_protected(self, path: str) -> bool:
        """检查路径是否受保护
        
        Args:
            path: 文件路径
            
        Returns:
            是否受保护
        """
        data = await self._load_data()
        return data.is_protected(path)
    
    async def filter_protected(
        self,
        files: List[MediaFile],
    ) -> Tuple[List[MediaFile], List[MediaFile]]:
        """分离受保护和未保护的文件
        
        Args:
            files: 文件列表
            
        Returns:
            (未保护文件列表, 受保护文件列表)
        """
        data = await self._load_data()
        
        unprotected: List[MediaFile] = []
        protected: List[MediaFile] = []
        
        for file in files:
            if data.is_protected(file.path):
                protected.append(file)
            else:
                unprotected.append(file)
        
        return unprotected, protected
    
    async def clear_all(self) -> int:
        """清空白名单
        
        Returns:
            清除的条目数量
        """
        data = await self._load_data()
        count = len(data.items)
        
        self._data = WhitelistData()
        await self._save_data()
        
        return count
    
    async def get_files(self) -> List[WhitelistItem]:
        """获取所有文件类型的白名单条目
        
        Returns:
            文件类型的白名单条目列表
        """
        data = await self._load_data()
        return [item for item in data.items if item.item_type == "file"]
    
    async def get_directories(self) -> List[WhitelistItem]:
        """获取所有目录类型的白名单条目
        
        Returns:
            目录类型的白名单条目列表
        """
        data = await self._load_data()
        return [item for item in data.items if item.item_type == "directory"]
    
    @property
    def total_count(self) -> int:
        """获取白名单条目总数"""
        if self._data is None:
            return 0
        return len(self._data.items)


# 全局单例
_whitelist_manager: Optional[WhitelistManager] = None


def get_whitelist_manager(
    config_store: Optional["ConfigStore"] = None,
) -> WhitelistManager:
    """获取全局白名单管理器实例
    
    Args:
        config_store: 配置存储
        
    Returns:
        白名单管理器实例
    """
    global _whitelist_manager
    if _whitelist_manager is None:
        _whitelist_manager = WhitelistManager(config_store)
    return _whitelist_manager
