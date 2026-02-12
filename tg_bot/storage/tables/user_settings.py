from __future__ import annotations

"""Per-user settings for tg_bot."""
import sqlite3
import time

from core.logging import get_biz_logger

from ..db import _conn, _with_retry, _release_conn

biz = get_biz_logger(__name__)


def get_lixian_dir_pick_mode(user_id: int) -> str:
    """Return per-user directory behavior for 115 offline."""
    uid = int(user_id or 0)
    if uid <= 0:
        return "default"
    c = _conn()
    try:
        row = c.execute(
            "SELECT lixian_dir_pick_mode FROM tg_user_settings WHERE user_id = ?",
            (uid,),
        ).fetchone()
        mode = str((row[0] if row else "") or "").strip().lower()
        if mode in {"ask", "default"}:
            return mode
        return "default"
    finally:
        _release_conn(c)


def set_lixian_dir_pick_mode(user_id: int, mode: str) -> None:
    uid = int(user_id or 0)
    if uid <= 0:
        return
    m = str(mode or "").strip().lower()
    if m not in {"ask", "default"}:
        m = "default"

    def _work(c):
        c.execute(
            "INSERT INTO tg_user_settings(user_id, lixian_dir_pick_mode, updated_at) VALUES(?, ?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET lixian_dir_pick_mode=excluded.lixian_dir_pick_mode, updated_at=excluded.updated_at",
            (uid, m, int(time.time())),
        )
        return True

    try:
        _with_retry(_work)
    except sqlite3.Error as e:
        biz.detail(
            "ℹ️ 设置离线目录选择模式失败：无法将用户的离线目录选择偏好写入数据库。"
            "可能原因：数据库锁定、磁盘空间不足或表结构损坏。"
            "影响：用户偏好设置未保存，下次将使用默认模式",
            用户ID=uid,
            模式=m,
            错误=str(e),
        )
        return


def toggle_lixian_dir_pick_mode(user_id: int) -> str:
    cur = get_lixian_dir_pick_mode(user_id)
    nxt = "ask" if cur != "ask" else "default"
    set_lixian_dir_pick_mode(user_id, nxt)
    return nxt
