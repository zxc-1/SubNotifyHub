"""115 网盘文件操作

实现分批获取文件列表、文件移动、删除等操作。
支持分批处理（每批 1000 个文件）以优化性能。
"""

from __future__ import annotations

import asyncio
import errno
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Protocol

from core.logging import get_biz_logger_adapter
from services.dedup.models.media import MediaFile

logger = get_biz_logger_adapter(__name__)


def _parse_cloud115_is_dir(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return False


def _extract_list_files_items(response: Dict[str, Any]) -> List[Any]:
    if not isinstance(response, dict):
        raise ValueError("Cloud115 list_files response must be an object")
    items = response.get("data")
    if items is None:
        return []
    if isinstance(items, dict):
        nested_items = items.get("data", [])
        if isinstance(nested_items, list):
            return nested_items
        raise ValueError("Cloud115 list_files data.data must be a list")
    if isinstance(items, list):
        return items
    raise ValueError("Cloud115 list_files data must be a list")


def _parse_cloud115_size(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


class Cloud115ClientProtocol(Protocol):
    """115 客户端协议"""

    async def list_files(
        self,
        cid: int = 0,
        offset: int = 0,
        limit: int = 1000,
    ) -> Dict[str, Any]:
        """列出目录下的文件"""
        ...

    async def get_storage_info(self) -> Dict[str, Any]:
        """获取存储信息"""
        ...

    async def move_files(
        self,
        file_ids: List[str],
        target_cid: int,
    ) -> bool:
        """移动文件"""
        ...

    async def delete_files(
        self,
        file_ids: List[str],
        to_recycle: bool = True,
    ) -> bool:
        """删除文件"""
        ...


@dataclass
class BatchConfig:
    """分批处理配置"""

    batch_size: int = 1000  # 每批文件数
    max_concurrent: int = 5  # 最大并发数
    delay_between_batches: float = 0.1  # 批次间延迟（秒）


@dataclass
class BatchResult:
    """分批处理结果"""

    total_items: int = 0
    processed_items: int = 0
    failed_items: int = 0
    batches_completed: int = 0
    errors: List[str] = field(default_factory=list)
    error_codes: List[str] = field(default_factory=list)


ProgressCallback = Callable[[int, int, str], None]
_SOURCE_ABSENT_115_ERRNOS = {20018, 50015, 90008, 231011, 430004}
_CLOUD115_ERRNO_KEYS = ("errno", "errNo", "errcode", "errCode", "code", "msg_code")


def is_cloud115_source_not_found(exc: BaseException) -> bool:
    """Recognize source-absent SDK errors without matching error text."""

    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, OSError) and getattr(current, "errno", None) == errno.ENOENT and _cloud115_response_errno(current) in _SOURCE_ABSENT_115_ERRNOS:
            return True
        cause = getattr(current, "__cause__", None) or getattr(current, "__context__", None)
        current = cause if isinstance(cause, BaseException) else None
    return False


def _cloud115_response_errno(exc: BaseException) -> int | None:
    candidates = (
        getattr(exc, "message", None),
        getattr(exc, "strerror", None),
        exc.args[1] if len(getattr(exc, "args", ())) > 1 else None,
    )
    for candidate in candidates:
        if not isinstance(candidate, Mapping):
            continue
        for key in _CLOUD115_ERRNO_KEYS:
            value = candidate.get(key)
            if value is None or isinstance(value, bool):
                continue
            try:
                return int(value)
            except (TypeError, ValueError):
                continue
    return None


class Cloud115FileOps:
    """115 网盘文件操作

    支持分批处理以优化大量文件的操作性能。
    """

    def __init__(
        self,
        client: Optional[Cloud115ClientProtocol] = None,
        config: Optional[BatchConfig] = None,
    ):
        """初始化

        Args:
            client: 115 客户端实例（可选，用于测试注入）
            config: 分批处理配置
        """
        self._client = client
        self._config = config or BatchConfig()

    @property
    def batch_size(self) -> int:
        """获取批次大小"""
        return self._config.batch_size

    async def _list_files_page(self, *, cid: int, offset: int) -> list[Any] | None:
        try:
            response = await self._client.list_files(  # type: ignore[union-attr]
                cid=cid,
                offset=offset,
                limit=self._config.batch_size,
            )
        except Exception as e:
            logger.detail(
                "115 list_files 失败（已中止当前目录扫描） - cid=%s offset=%s limit=%s err=%s",
                cid,
                offset,
                self._config.batch_size,
                type(e).__name__,
                exc_info=True,
            )
            return None
        return response.get("data", [])

    @staticmethod
    def _emit_scan_progress(
        progress_callback: Optional[ProgressCallback],
        *,
        scanned_count: int,
        file_info: MediaFile,
    ) -> None:
        if progress_callback:
            progress_callback(scanned_count, scanned_count, file_info.path or file_info.name)

    def _collect_listed_items(
        self,
        items: list[Any],
        *,
        recursive: bool,
        video_only: bool,
        directories_to_scan: List[int],
        all_files: List[MediaFile],
        scanned_count: int,
        progress_callback: Optional[ProgressCallback],
    ) -> int:
        for item in items:
            if not isinstance(item, dict):
                continue
            file_info = self._extract_file_info(item)
            if file_info.is_directory:
                if recursive:
                    try:
                        directories_to_scan.append(int(file_info.file_id))
                    except (ValueError, TypeError):
                        continue
            elif video_only and not self._is_video_file(file_info.name):
                continue
            elif not str(file_info.file_id or "").strip():
                continue
            else:
                all_files.append(file_info)

            scanned_count += 1
            self._emit_scan_progress(progress_callback, scanned_count=scanned_count, file_info=file_info)
        return scanned_count

    async def _sleep_between_list_batches(self) -> None:
        if self._config.delay_between_batches > 0:
            await asyncio.sleep(self._config.delay_between_batches)

    async def _scan_directory_files(
        self,
        *,
        current_cid: int,
        recursive: bool,
        video_only: bool,
        directories_to_scan: List[int],
        all_files: List[MediaFile],
        scanned_count: int,
        progress_callback: Optional[ProgressCallback],
    ) -> int:
        offset = 0
        while True:
            items = await self._list_files_page(cid=current_cid, offset=offset)
            if not items:
                break
            scanned_count = self._collect_listed_items(
                items,
                recursive=recursive,
                video_only=video_only,
                directories_to_scan=directories_to_scan,
                all_files=all_files,
                scanned_count=scanned_count,
                progress_callback=progress_callback,
            )
            if len(items) < self._config.batch_size:
                break
            offset += self._config.batch_size
            await self._sleep_between_list_batches()
        return scanned_count

    async def list_all_files(
        self,
        cid: int = 0,
        recursive: bool = True,
        video_only: bool = True,
        progress_callback: Optional[ProgressCallback] = None,
    ) -> List[MediaFile]:
        """递归列出所有文件（分批获取）

        Args:
            cid: 目录 ID（0 表示根目录）
            recursive: 是否递归子目录
            video_only: 是否仅返回视频文件
            progress_callback: 进度回调函数 (scanned, total, current_path)

        Returns:
            媒体文件列表
        """
        if self._client is None:
            return []

        all_files: List[MediaFile] = []
        directories_to_scan: List[int] = [cid]
        scanned_count = 0

        while directories_to_scan:
            current_cid = directories_to_scan.pop(0)
            scanned_count = await self._scan_directory_files(
                current_cid=current_cid,
                recursive=recursive,
                video_only=video_only,
                directories_to_scan=directories_to_scan,
                all_files=all_files,
                scanned_count=scanned_count,
                progress_callback=progress_callback,
            )

        return all_files

    async def list_files_batch(
        self,
        cid: int = 0,
        offset: int = 0,
        limit: Optional[int] = None,
    ) -> tuple[List[MediaFile], bool]:
        """获取单批文件

        Args:
            cid: 目录 ID
            offset: 偏移量
            limit: 限制数量（默认使用配置的 batch_size）

        Returns:
            (文件列表, 是否还有更多)
        """
        if self._client is None:
            return [], False

        batch_limit = limit or self._config.batch_size

        try:
            response = await self._client.list_files(
                cid=cid,
                offset=offset,
                limit=batch_limit,
            )
        except Exception as e:
            logger.detail(
                "115 list_files_batch 失败 - cid=%s offset=%s limit=%s err=%s",
                cid,
                offset,
                batch_limit,
                type(e).__name__,
                exc_info=True,
            )
            return [], False

        items = _extract_list_files_items(response)
        files: List[MediaFile] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            file_info = self._extract_file_info(item)
            if not file_info.is_directory and str(file_info.file_id or "").strip():
                files.append(file_info)

        has_more = len(items) >= batch_limit
        return files, has_more

    async def move_files_batch(
        self,
        file_ids: List[str],
        target_cid: int,
        progress_callback: Optional[ProgressCallback] = None,
    ) -> BatchResult:
        """分批移动文件

        Args:
            file_ids: 文件 ID 列表
            target_cid: 目标目录 ID
            progress_callback: 进度回调

        Returns:
            批处理结果
        """
        return await self._batch_operation(
            file_ids,
            lambda ids: self._move_batch(ids, target_cid),
            progress_callback,
        )

    async def delete_files_batch(
        self,
        file_ids: List[str],
        to_recycle: bool = True,
        progress_callback: Optional[ProgressCallback] = None,
    ) -> BatchResult:
        """分批删除文件

        Args:
            file_ids: 文件 ID 列表
            to_recycle: 是否移到回收站
            progress_callback: 进度回调

        Returns:
            批处理结果
        """
        return await self._batch_operation(
            file_ids,
            lambda ids: self._delete_batch(ids, to_recycle),
            progress_callback,
        )

    async def _batch_operation(
        self,
        items: List[str],
        operation: Callable[[List[str]], Any],
        progress_callback: Optional[ProgressCallback] = None,
    ) -> BatchResult:
        """执行分批操作

        Args:
            items: 要处理的项目列表
            operation: 批处理操作函数
            progress_callback: 进度回调

        Returns:
            批处理结果
        """
        result = BatchResult(total_items=len(items))

        # 分批
        batches = [items[i : i + self._config.batch_size] for i in range(0, len(items), self._config.batch_size)]

        for batch_idx, batch in enumerate(batches):
            try:
                operation_result = await operation(batch)
                if operation_result is False:
                    result.failed_items += len(batch)
                    result.errors.append(f"Batch {batch_idx} returned false")
                elif operation_result is True:
                    result.processed_items += len(batch)
                    result.batches_completed += 1
                else:
                    result.failed_items += len(batch)
                    result.errors.append(f"Batch {batch_idx} returned non-true result")
            except Exception as e:
                result.failed_items += len(batch)
                result.errors.append(f"Batch {batch_idx}: {str(e)}")
                if is_cloud115_source_not_found(e):
                    result.error_codes.append("REMOTE_SOURCE_NOT_FOUND")

            if progress_callback:
                progress_callback(
                    result.processed_items,
                    result.total_items,
                    f"Batch {batch_idx + 1}/{len(batches)}",
                )

            # 批次间延迟
            if self._config.delay_between_batches > 0:
                await asyncio.sleep(self._config.delay_between_batches)

        return result

    async def _move_batch(self, file_ids: List[str], target_cid: int) -> bool:
        """移动一批文件"""
        if self._client is None:
            return False
        return await self._client.move_files(file_ids, target_cid)

    async def _delete_batch(self, file_ids: List[str], to_recycle: bool) -> bool:
        """删除一批文件"""
        if self._client is None:
            return False
        return await self._client.delete_files(file_ids, to_recycle)

    def _extract_file_info(self, item: Dict[str, Any]) -> MediaFile:
        """从 115 API 返回的 item 中提取文件信息

        字段映射：
        - fid/file_id/id -> file_id
        - n/file_name/name -> name
        - s/size/file_size -> size
        - sha -> sha1
        - pick_code/pc -> pick_code
        - cid/parent_id -> parent_id
        - te/time_edit -> modified_time
        """
        file_id = str(item.get("fid") or item.get("file_id") or item.get("id") or item.get("cid") or "")  # 目录使用 cid

        name = item.get("n") or item.get("file_name") or item.get("name") or ""

        size = _parse_cloud115_size(item.get("s") or item.get("size") or item.get("file_size"))

        sha1 = item.get("sha") or item.get("sha1") or ""

        pick_code = item.get("pick_code") or item.get("pc") or ""

        # 判断是否为目录
        is_directory = bool(
            (item.get("cid") and not item.get("fid")) or _parse_cloud115_is_dir(item.get("is_dir")) or str(item.get("type") or "").strip().lower() == "folder"
        )

        # 路径
        path = item.get("path") or item.get("p") or ""
        if not name and path:
            name = os.path.basename(str(path)) or str(path)

        return MediaFile(
            file_id=file_id,
            name=name,
            path=path,
            size=size,
            sha1=sha1,
            pick_code=pick_code,
            is_directory=is_directory,
        )

    def _is_video_file(self, name: str) -> bool:
        """检查是否为视频文件"""
        video_extensions = {
            ".mp4",
            ".mkv",
            ".avi",
            ".mov",
            ".wmv",
            ".flv",
            ".webm",
            ".m4v",
            ".ts",
            ".m2ts",
            ".iso",
            ".bdmv",
            ".vob",
        }
        name_lower = name.lower()
        return any(name_lower.endswith(ext) for ext in video_extensions)

    async def get_thumbnail_url(self, file_id: str, pick_code: str) -> Optional[str]:
        """获取文件缩略图 URL

        Args:
            file_id: 文件 ID
            pick_code: 文件 pick_code

        Returns:
            缩略图 URL 或 None
        """
        if not pick_code:
            return None
        # 115 缩略图 URL 格式
        return f"https://thumb.115.com/?pickcode={pick_code}&size=240"

    async def move_file(self, file_id: str, target_cid: int) -> bool:
        """移动单个文件

        Args:
            file_id: 文件 ID
            target_cid: 目标目录 ID

        Returns:
            是否成功
        """
        if self._client is None:
            return False
        return (await self._client.move_files([file_id], target_cid)) is True

    async def delete_file(self, file_id: str, to_recycle: bool = True) -> bool:
        """删除单个文件

        Args:
            file_id: 文件 ID
            to_recycle: 是否移到回收站

        Returns:
            是否成功
        """
        if self._client is None:
            return False
        return (await self._client.delete_files([file_id], to_recycle)) is True


# 单例实例
_cloud115_ops: Optional[Cloud115FileOps] = None


def get_cloud115_ops(
    client: Optional[Cloud115ClientProtocol] = None,
    config: Optional[BatchConfig] = None,
) -> Cloud115FileOps:
    """获取 Cloud115FileOps 实例

    Args:
        client: 115 客户端（首次调用时设置）
        config: 分批配置

    Returns:
        Cloud115FileOps 实例
    """
    global _cloud115_ops
    if _cloud115_ops is None or client is not None:
        _cloud115_ops = Cloud115FileOps(client, config)
    return _cloud115_ops
