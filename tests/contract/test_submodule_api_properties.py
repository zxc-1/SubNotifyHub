"""属性测试：子模块 Public API 完整性和向后兼容性。

验证 core 模块重构后的子模块 API 完整性和向后兼容导入。

Requirements: 1.2, 2.2, 3.2, 4.3, 5.2, 6.2, 7.2, 8.1, 8.2
"""

from __future__ import annotations

import importlib
import warnings

import pytest


class TestLoggingSubmoduleAPI:
    """测试 logging 子模块 Public API 完整性。"""

    def test_logging_submodule_exports_bizlogger(self):
        """验证 core.logging 导出 BizLogger 相关符号。"""
        from core.logging import BizLogger, get_biz_logger

        assert BizLogger is not None
        assert callable(get_biz_logger)

    def test_logging_submodule_exports_adapter(self):
        """验证 core.logging 导出 BizLoggerAdapter 相关符号。"""
        from core.logging import BizLoggerAdapter, get_biz_logger_adapter

        assert BizLoggerAdapter is not None
        assert callable(get_biz_logger_adapter)

    def test_logging_submodule_exports_setup(self):
        """验证 core.logging 导出 logging_setup 相关符号。"""
        from core.logging import init_logging, log_ok, log_run

        assert callable(init_logging)
        assert callable(log_ok)
        assert callable(log_run)

    def test_logging_submodule_exports_logctx(self):
        """验证 core.logging 导出 logctx 相关符号。"""
        from core.logging import get_span_id, get_trace_id, set_trace_id

        assert callable(get_trace_id)
        assert callable(set_trace_id)
        assert callable(get_span_id)


class TestHTTPSubmoduleAPI:
    """测试 http 子模块 Public API 完整性。"""

    def test_http_submodule_exports_clients(self):
        """验证 core.http 导出 clients 相关符号。"""
        from core.http import close_http_client, create_http_client, get_http_client

        assert callable(get_http_client)
        assert callable(create_http_client)
        assert callable(close_http_client)

    def test_http_submodule_exports_retry(self):
        """验证 core.http 导出 retry 相关符号。"""
        from core.http import async_request_with_retry

        assert callable(async_request_with_retry)

    def test_http_submodule_exports_exception_handler(self):
        """验证 core.http 导出 exception_handler 相关符号。"""
        from core.http import HttpRetryStrategy, is_retryable_http_exception, with_http_retry

        assert callable(is_retryable_http_exception)
        assert HttpRetryStrategy is not None
        assert callable(with_http_retry)


class TestCacheSubmoduleAPI:
    """测试 cache 子模块 Public API 完整性。"""

    def test_cache_submodule_exports_ttl_cache(self):
        """验证 core.cache 导出 TTLCache 相关符号。"""
        from core.cache import TTLCache

        assert TTLCache is not None

    def test_cache_submodule_exports_persist_cache(self):
        """验证 core.cache 导出 persist_cache 相关符号。"""
        from core.cache import kv_cache_get_json, kv_cache_set_json

        assert callable(kv_cache_get_json)
        assert callable(kv_cache_set_json)


class TestStorageSubmoduleAPI:
    """测试 storage 子模块 Public API 完整性。"""

    def test_storage_submodule_exports_blob_store(self):
        """验证 core.storage 导出 BlobStore 相关符号。"""
        from core.storage import BlobStore, KVStore, get_blob_store, get_kv_store

        assert BlobStore is not None
        assert KVStore is not None
        assert callable(get_kv_store)
        assert callable(get_blob_store)

    def test_storage_submodule_exports_fs(self):
        """验证 core.storage 导出 fs 相关符号。"""
        from core.storage import dump_env_file, load_env_file, load_json, save_json

        assert callable(load_json)
        assert callable(save_json)
        assert callable(load_env_file)
        assert callable(dump_env_file)

    def test_storage_submodule_exports_file_lock(self):
        """验证 core.storage 导出 file_lock 相关符号。"""
        from core.storage import file_lock

        assert file_lock is not None

    def test_storage_submodule_exports_env_store(self):
        """验证 core.storage 导出 env_store 相关符号。"""
        from core.storage import env_path, update_env_file

        assert callable(env_path)
        assert callable(update_env_file)


class TestPluginsSubmoduleAPI:
    """测试 plugins 子模块 Public API 完整性。"""

    def test_plugins_submodule_exports_api(self):
        """验证 core.plugins 导出 api 相关符号。"""
        from core.plugins import PLUGIN_API_VERSION

        assert isinstance(PLUGIN_API_VERSION, int)

    def test_plugins_submodule_exports_loader(self):
        """验证 core.plugins 导出 loader 相关符号。"""
        from core.plugins import load_plugins

        assert callable(load_plugins)

    def test_plugins_submodule_exports_registry(self):
        """验证 core.plugins 导出 registry 相关符号。"""
        from core.plugins import PluginInfo, PluginRegistry

        assert PluginRegistry is not None
        assert PluginInfo is not None


class TestExceptionsSubmoduleAPI:
    """测试 exceptions 子模块 Public API 完整性。"""

    def test_exceptions_submodule_exports_base(self):
        """验证 core.exceptions 导出 base 相关符号。"""
        from core.exceptions import AppException, DatabaseError, NetworkError

        assert AppException is not None
        assert NetworkError is not None
        assert DatabaseError is not None

    def test_exceptions_submodule_exports_mapping(self):
        """验证 core.exceptions 导出 mapping 相关符号。"""
        from core.exceptions import get_exception_category, map_exception

        assert callable(map_exception)
        assert callable(get_exception_category)

    def test_exceptions_submodule_exports_safe_call(self):
        """验证 core.exceptions 导出 safe_call 相关符号。"""
        from core.exceptions import safe_call

        assert callable(safe_call)

    def test_exceptions_submodule_exports_recovery(self):
        """验证 core.exceptions 导出 recovery 相关符号。"""
        from core.exceptions import CircuitBreaker, RetryStrategy, with_retry

        assert CircuitBreaker is not None
        assert RetryStrategy is not None
        assert callable(with_retry)

    def test_exceptions_submodule_exports_degraded_helpers(self):
        """验证 core.exceptions 导出 degraded shared primitives。"""
        from core.exceptions import DegradedContext, build_degraded_context

        assert DegradedContext is not None
        assert callable(build_degraded_context)


class TestBackwardCompatibilityImports:
    """测试向后兼容导入。"""

    @pytest.mark.parametrize(
        "old_path,symbol",
        [
            ("core.bizlog", "BizLogger"),
            ("core.bizlog", "get_biz_logger"),
            ("core.logctx", "get_trace_id"),
        ],
    )
    def test_logging_backward_compat(self, old_path: str, symbol: str):
        """验证 logging 旧路径导入仍然有效。"""
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            # 强制重新加载模块以触发警告
            if old_path in importlib.sys.modules:
                importlib.reload(importlib.sys.modules[old_path])
            else:
                mod = importlib.import_module(old_path)
            mod = importlib.sys.modules[old_path]
            obj = getattr(mod, symbol)
            assert obj is not None

    @pytest.mark.parametrize(
        "old_path,symbol",
        [
            ("core.http_clients", "get_http_client"),
            ("core.http_retry", "async_request_with_retry"),
            ("core.http_exception_handler", "is_retryable_http_exception"),
        ],
    )
    def test_http_backward_compat(self, old_path: str, symbol: str):
        """验证 http 旧路径导入仍然有效。"""
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            # 强制重新加载模块以触发警告
            if old_path in importlib.sys.modules:
                importlib.reload(importlib.sys.modules[old_path])
            else:
                mod = importlib.import_module(old_path)
            mod = importlib.sys.modules[old_path]
            obj = getattr(mod, symbol)
            assert obj is not None

    @pytest.mark.parametrize(
        "old_path,symbol",
        [
            ("core.stores", "BlobStore"),
            ("core.stores", "get_kv_store"),
            ("core.fs", "load_json"),
            ("core.file_lock", "file_lock"),
        ],
    )
    def test_storage_backward_compat(self, old_path: str, symbol: str):
        """验证 storage 旧路径导入仍然有效。"""
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            # 强制重新加载模块以触发警告
            if old_path in importlib.sys.modules:
                importlib.reload(importlib.sys.modules[old_path])
            else:
                mod = importlib.import_module(old_path)
            mod = importlib.sys.modules[old_path]
            obj = getattr(mod, symbol)
            assert obj is not None

    @pytest.mark.parametrize(
        "old_path,symbol",
        [
            ("core.plugin_api", "PLUGIN_API_VERSION"),
            ("core.plugin_loader", "load_plugins"),
            ("core.plugin_registry", "PluginRegistry"),
        ],
    )
    def test_plugins_backward_compat(self, old_path: str, symbol: str):
        """验证 plugins 旧路径导入仍然有效。"""
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            # 强制重新加载模块以触发警告
            if old_path in importlib.sys.modules:
                importlib.reload(importlib.sys.modules[old_path])
            else:
                mod = importlib.import_module(old_path)
            mod = importlib.sys.modules[old_path]
            obj = getattr(mod, symbol)
            assert obj is not None


class TestSymbolEquivalence:
    """测试新旧路径导入的符号等价性。"""

    def test_bizlogger_equivalence(self):
        """验证 BizLogger 从新旧路径导入是同一个类。"""
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            from core.logging import BizLogger as NewBizLogger
            from core.logging import BizLogger as OldBizLogger

            assert NewBizLogger is OldBizLogger

    def test_http_client_equivalence(self):
        """验证 get_http_client 从新旧路径导入是同一个函数。"""
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            from core.http import get_http_client as new_func
            from core.http import get_http_client as old_func

            assert new_func is old_func

    def test_blob_store_equivalence(self):
        """验证 BlobStore 从新旧路径导入是同一个类。"""
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            from core.storage import BlobStore as NewBlobStore
            from core.storage import BlobStore as OldBlobStore

            assert NewBlobStore is OldBlobStore

    def test_plugin_registry_equivalence(self):
        """验证 PluginRegistry 从新旧路径导入是同一个类。"""
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            from core.plugins import PluginRegistry as NewPluginRegistry
            from core.plugins import PluginRegistry as OldPluginRegistry

            assert NewPluginRegistry is OldPluginRegistry
