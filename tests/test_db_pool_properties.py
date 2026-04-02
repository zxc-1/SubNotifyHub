"""数据库连接池属性测试"""

from __future__ import annotations

import os
import tempfile
import threading
import time
from typing import List

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from core.db.pool_config import PoolConfig
from core.db.sync_pool import SyncConnectionPool
from core.exceptions.base import ConfigurationError, DatabaseError


def create_temp_db() -> str:
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    return path


def cleanup_temp_db(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


def get_small_pool_config() -> PoolConfig:
    return PoolConfig(min_size=0, max_size=5, max_idle_time=60.0, connection_timeout=5.0)


COMMON_SETTINGS = dict(
    max_examples=100,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)


@settings(**COMMON_SETTINGS)
@given(
    num_threads=st.integers(min_value=2, max_value=10),
    operations_per_thread=st.integers(min_value=3, max_value=10),
)
def test_prop1_thread_safety(num_threads: int, operations_per_thread: int):
    """Property 1: 同步连接池线程安全"""
    import uuid

    db_name = f"file:test_{uuid.uuid4().hex}?mode=memory&cache=shared"
    pool = SyncConnectionPool(db_name, get_small_pool_config())
    errors: List[Exception] = []
    successful_ops = 0
    exhausted_count = 0
    lock = threading.Lock()

    def worker():
        nonlocal successful_ops, exhausted_count
        for _ in range(operations_per_thread):
            conn = None
            try:
                conn = pool.acquire()
                conn.execute("SELECT 1").fetchone()
                time.sleep(0.001)
                pool.release(conn)
                conn = None
                with lock:
                    successful_ops += 1
            except (ConfigurationError, DatabaseError) as e:
                if "Pool exhausted" in str(e):
                    with lock:
                        exhausted_count += 1
                elif "Pool is closed" not in str(e):
                    with lock:
                        errors.append(e)
            except Exception as e:
                with lock:
                    errors.append(e)
            finally:
                if conn is not None:
                    try:
                        pool.release(conn)
                    except Exception as e:
                        with lock:
                            errors.append(e)

    threads = []
    for _ in range(num_threads):
        t = threading.Thread(target=worker)
        threads.append(t)
        t.start()

    for t in threads:
        t.join(timeout=30)

    pool.close()

    assert len(errors) == 0, f"线程执行出错: {errors}"
    total_ops = num_threads * operations_per_thread
    assert successful_ops + exhausted_count == total_ops
    assert pool.stats["active"] == 0


@settings(**COMMON_SETTINGS)
@given(num_cycles=st.integers(min_value=3, max_value=20))
def test_prop2_connection_reuse(num_cycles: int):
    """Property 2: 连接复用"""
    temp_db_path = create_temp_db()
    try:
        config = PoolConfig(min_size=0, max_size=5, max_idle_time=300.0, connection_timeout=5.0)
        pool = SyncConnectionPool(temp_db_path, config)
        conn1 = pool.acquire()
        initial_created = pool.stats["total_created"]
        pool.release(conn1)
        for _ in range(num_cycles):
            conn = pool.acquire()
            conn.execute("SELECT 1").fetchone()
            pool.release(conn)
        final_stats = pool.stats
        pool.close()
        assert final_stats["total_created"] == initial_created
        assert final_stats["total_reused"] == num_cycles
    finally:
        cleanup_temp_db(temp_db_path)


@settings(**COMMON_SETTINGS)
@given(num_bad_connections=st.integers(min_value=1, max_value=5))
def test_prop3_health_check(num_bad_connections: int):
    """Property 3: 健康检查"""
    temp_db_path = create_temp_db()
    try:
        config = PoolConfig(min_size=0, max_size=10, max_idle_time=300.0, connection_timeout=5.0)
        pool = SyncConnectionPool(temp_db_path, config)
        for _ in range(num_bad_connections):
            conn = pool.acquire()
            conn.close()
            pool.release(conn)
        created_before = pool.stats["total_created"]
        conn = pool.acquire()
        result = conn.execute("SELECT 1").fetchone()
        assert result == (1,)
        pool.release(conn)
        created_after = pool.stats["total_created"]
        pool.close()
        assert created_after > created_before
    finally:
        cleanup_temp_db(temp_db_path)


@settings(**COMMON_SETTINGS)
@given(should_raise=st.booleans())
def test_prop5_context_manager(should_raise: bool):
    """Property 5: 上下文管理器行为"""
    temp_db_path = create_temp_db()
    small_pool_config = get_small_pool_config()
    try:
        pool = SyncConnectionPool(temp_db_path, small_pool_config)
        with pool.connection() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS test_cm (id INTEGER PRIMARY KEY, value TEXT)")
        initial_active = pool.stats["active"]
        if should_raise:
            try:
                with pool.connection() as conn:
                    conn.execute("INSERT INTO test_cm (value) VALUES ('test')")
                    raise ValueError("测试异常")
            except ValueError:
                pass
            assert pool.stats["active"] == initial_active
            with pool.connection() as conn:
                result = conn.execute("SELECT COUNT(*) FROM test_cm WHERE value = 'test'").fetchone()
                assert result[0] == 0
        else:
            with pool.connection() as conn:
                conn.execute("INSERT INTO test_cm (value) VALUES ('normal')")
            assert pool.stats["active"] == initial_active
            with pool.connection() as conn:
                result = conn.execute("SELECT COUNT(*) FROM test_cm WHERE value = 'normal'").fetchone()
                assert result[0] >= 1
        pool.close()
    finally:
        cleanup_temp_db(temp_db_path)


@settings(**COMMON_SETTINGS)
@given(operations=st.lists(st.sampled_from(["acquire", "release"]), min_size=5, max_size=30))
def test_prop6_metrics_accuracy(operations: List[str]):
    """Property 6: 指标准确性"""
    temp_db_path = create_temp_db()
    try:
        config = PoolConfig(min_size=0, max_size=10, max_idle_time=300.0, connection_timeout=5.0)
        pool = SyncConnectionPool(temp_db_path, config)
        held_connections = []
        for op in operations:
            if op == "acquire" and len(held_connections) < config.max_size:
                try:
                    conn = pool.acquire()
                    held_connections.append(conn)
                except DatabaseError:
                    pass
            elif op == "release" and held_connections:
                conn = held_connections.pop()
                pool.release(conn)
        stats = pool.stats
        assert stats["active"] == len(held_connections)
        for conn in held_connections:
            pool.release(conn)
        final_stats = pool.stats
        assert final_stats["active"] == 0
        pool.close()
    finally:
        cleanup_temp_db(temp_db_path)


@settings(**COMMON_SETTINGS)
@given(
    num_connections=st.integers(min_value=1, max_value=5),
    release_delay=st.floats(min_value=0.05, max_value=0.2),
)
def test_prop7_graceful_shutdown(num_connections: int, release_delay: float):
    """Property 7: 优雅关闭"""
    temp_db_path = create_temp_db()
    try:
        config = PoolConfig(min_size=0, max_size=10, max_idle_time=300.0, connection_timeout=5.0)
        pool = SyncConnectionPool(temp_db_path, config)
        connections = []
        for _ in range(num_connections):
            conn = pool.acquire()
            connections.append(conn)
        assert pool.stats["active"] == num_connections

        def release_connections():
            time.sleep(release_delay)
            for conn in connections:
                pool.release(conn)

        release_thread = threading.Thread(target=release_connections)
        release_thread.start()
        pool.close(timeout=5.0)
        release_thread.join(timeout=1.0)
        assert pool.is_closed
        with pytest.raises(ConfigurationError, match="Pool is closed"):
            pool.acquire()
    finally:
        cleanup_temp_db(temp_db_path)
