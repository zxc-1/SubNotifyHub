from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import re
import time
import uuid
from typing import Any, Dict, List

from core.logging import get_biz_logger
from core.logging.logctx import get_trace_id
from core.task_registry import create_task_logged
from forward_bridge.mh_api import mh_fetch_default_115_cookie
from integrations.cloud115.client import Cloud115Client
from ports.settings_provider import get_settings
from ports.stores import get_kv_store, get_kv_store_async

biz = get_biz_logger(__name__)

# -----------------------------
# QR login state (kv + in-mem)
# -----------------------------
_CLOUD115_QR_SESSIONS: Dict[str, Dict[str, Any]] = {}
_CLOUD115_QR_TTL_SEC = 300
_CLOUD115_QR_POLL_INTERVAL_SEC = 2.0
_CLOUD115_QR_TASKS: Dict[str, "asyncio.Task[None]"] = {}


def _emit_qr_status(qid: str, state: Dict[str, Any]) -> None:
    """通过 WebSocket 推送二维码状态变更（非阻塞，失败静默）。"""
    if not qid:
        return
    try:
        from core.suppress import suppress
        from core.websocket import emit, get_event_bus
        from core.websocket.channels import config_cloud115_qr_channel

        bus = get_event_bus()
        if not bus.is_active:
            return

        # 只推送前端需要的字段，避免泄露内部 token
        payload = {
            "status": int(state.get("status") or 0),
            "detail": str(state.get("detail") or ""),
            "cookie": str(state.get("cookie") or ""),
            "updated_at": float(state.get("updated_at") or 0),
        }
        try:
            emit(config_cloud115_qr_channel(qid), "status_change", payload)
        except Exception as push_err:
            suppress(site="cloud115:qr_websocket_push", exc=push_err, logger=None, fallback=None)
    except Exception as e:
        # 外层异常：导入失败、事件总线未初始化等，静默忽略（WebSocket 推送是非阻塞增强功能）
        from core.suppress import suppress

        suppress(site="cloud115:qr_websocket_outer", exc=e, logger=None, fallback=None)


def _cloud115_qr_pack_token(token: Dict[str, Any]) -> str:
    """Pack 115 qrcode token (uid/time/sign) to an urlsafe string."""
    try:
        raw = json.dumps(token, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        b64 = base64.urlsafe_b64encode(raw).decode("ascii")
        return b64.rstrip("=")
    except (ValueError, TypeError, KeyError) as e:
        biz.warn_once("打包 115 二维码 token 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        return ""


def _cloud115_qr_unpack_token(qtoken: str) -> Dict[str, Any]:
    """Inverse of _cloud115_qr_pack_token."""
    qtoken = str(qtoken or "").strip()
    if not qtoken:
        return {}
    try:
        pad = "=" * ((4 - (len(qtoken) % 4)) % 4)
        raw = base64.urlsafe_b64decode((qtoken + pad).encode("ascii"))
        obj = json.loads(raw.decode("utf-8"))
        return obj if isinstance(obj, dict) else {}
    except (ValueError, TypeError) as e:
        biz.warn_once(
            "解包 115 二维码 token 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", qtoken=qtoken[:20] + "...", exc=e
        )
        return {}


def _cloud115_qr_key(token: Dict[str, Any]) -> str:
    """Stable key for a QR token (uid/time/sign)."""
    try:
        uid = str(token.get("uid") or "").strip()
        t = str(token.get("time") or "").strip()
        sign = str(token.get("sign") or "").strip()
        raw = f"{uid}|{t}|{sign}".encode("utf-8", "ignore")
        return hashlib.sha1(raw).hexdigest()
    except (ValueError, TypeError, KeyError):
        return uuid.uuid4().hex


def _cloud115_qr_dbkey(key: str) -> str:
    return f"cloud115_qr:{str(key)}"


def _cloud115_qr_gc() -> None:
    """Best-effort in-memory GC.

    NOTE: This is intentionally sync and avoids touching SQLite KV to prevent
    blocking the event loop when called from async contexts. Use
    :func:`_cloud115_qr_gc_async` for persistent GC.
    """
    now = time.time()
    for k, v in list(_CLOUD115_QR_SESSIONS.items()):
        ts = float(v.get("ts") or 0)
        if (now - ts) > _CLOUD115_QR_TTL_SEC:
            _CLOUD115_QR_SESSIONS.pop(k, None)


async def _cloud115_qr_gc_async() -> None:
    """Best-effort in-memory + persistent cache GC (async, non-blocking)."""
    _cloud115_qr_gc()
    try:
        await get_kv_store_async().purge_expired()
    except (RuntimeError, OSError, ValueError, TypeError):
        biz.warn_once("⚠️ 非关键异常已忽略：清理过期 KV 缓存失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc_info=True)


def _cloud115_qr_read_state(key: str) -> Dict[str, Any]:
    """Sync read (may block). Prefer :func:`_cloud115_qr_read_state_async` in async code."""
    st = get_kv_store().get_json(_cloud115_qr_dbkey(key))
    return st if isinstance(st, dict) else {}


async def _cloud115_qr_read_state_async(key: str) -> Dict[str, Any]:
    st = await get_kv_store_async().get_json(_cloud115_qr_dbkey(key))
    return st if isinstance(st, dict) else {}


def _cloud115_qr_write_state(key: str, st: Dict[str, Any]) -> None:
    """Sync write (may block). Prefer :func:`_cloud115_qr_write_state_async` in async code."""
    get_kv_store().set_json(_cloud115_qr_dbkey(key), st, ttl_sec=_CLOUD115_QR_TTL_SEC)


async def _cloud115_qr_write_state_async(key: str, st: Dict[str, Any]) -> None:
    await get_kv_store_async().set_json(_cloud115_qr_dbkey(key), st, ttl_sec=_CLOUD115_QR_TTL_SEC)


async def _cloud115_qr_handle_poll_error(key: str, st: Dict[str, Any], e: Exception, qid: str) -> tuple[int, float]:
    """处理轮询错误，返回 (status, backoff)。"""
    msg = str(e)
    s = int(st.get("status") or 0)
    if "40199002" in msg or "key invalid" in msg:
        status = -1
        detail = "二维码已失效，请重新生成"
    else:
        detail = f"poll_error: {msg}"
        status = s if s in (0, 1) else 0

    st.update({"status": int(status), "detail": detail, "updated_at": time.time()})
    await _cloud115_qr_write_state_async(key, st)
    _emit_qr_status(qid, st)

    if status in (-1, -2):
        return status, 0.0

    backoff = min(5.0, max(st.get("backoff", 0.0), 0.5) + 0.5)
    return status, backoff


async def _cloud115_qr_exchange_cookie(key: str, st: Dict[str, Any], uid: str, qid: str, P115Client: Any, check_response: Any) -> None:
    """交换 cookie（status==2 时调用）。"""
    try:
        st2 = await _cloud115_qr_read_state_async(key) or {}
        app = str(st2.get("app") or "").strip() or "alipaymini"
        result = await asyncio.wait_for(
            P115Client.login_qrcode_scan_result(uid, app=app, async_=True),
            timeout=12.0,
        )
        result = check_response(result)
        cookies = result.get("data", {}).get("cookie") or {}
        if isinstance(cookies, dict) and cookies:
            cookie_str = "; ".join([f"{k}={v}" for k, v in cookies.items()])
            st.update({"status": 2, "cookie": cookie_str, "detail": "", "updated_at": time.time(), "app": app})
        else:
            st.update(
                {
                    "status": 2,
                    "cookie": "",
                    "detail": "扫码已完成，但未获取到 cookie",
                    "updated_at": time.time(),
                    "app": app,
                }
            )
    except Exception as e:
        st2 = await _cloud115_qr_read_state_async(key) or {}
        app = str(st2.get("app") or "").strip() or "alipaymini"
        st.update(
            {
                "status": 2,
                "cookie": "",
                "detail": f"cookie 获取失败：{e}",
                "updated_at": time.time(),
                "app": app,
            }
        )
    await _cloud115_qr_write_state_async(key, st)
    _emit_qr_status(qid, st)


async def _cloud115_qr_init_state(key: str, token: Dict[str, Any], uid: str, qid: str) -> None:
    """初始化二维码状态（如果不存在）。"""
    st0 = await _cloud115_qr_read_state_async(key)
    if not st0:
        st_init = {
            "ts": time.time(),
            "uid": uid,
            "token": token,
            "status": 0,
            "detail": "",
            "cookie": "",
            "updated_at": time.time(),
        }
        await _cloud115_qr_write_state_async(key, st_init)
        _emit_qr_status(qid, st_init)


async def _cloud115_qr_poll_status(key: str, token: Dict[str, Any], qid: str, P115Client: Any, check_response: Any) -> tuple[int, float]:
    """轮询二维码状态，返回 (status, backoff)。"""
    st = await _cloud115_qr_read_state_async(key)
    if not st:
        return -2, 0.0

    s = int(st.get("status") or 0)
    if s in (2, -1, -2):
        return s, 0.0

    try:
        status_resp = await asyncio.wait_for(
            P115Client.login_qrcode_scan_status(token, async_=True),
            timeout=10.0,
        )
        status_resp = check_response(status_resp)
        status = int((status_resp.get("data") or {}).get("status", 0))
        st.update({"status": int(status), "detail": "", "updated_at": time.time()})
        await _cloud115_qr_write_state_async(key, st)
        _emit_qr_status(qid, st)
        return status, 0.0
    except Exception as e:
        status, backoff = await _cloud115_qr_handle_poll_error(key, st, e, qid)
        return status, backoff


async def _cloud115_qr_poller(key: str, token: Dict[str, Any], uid: str, qid: str = "") -> None:
    """Background poller that talks to 115 and updates kv_cache."""
    if key in _CLOUD115_QR_TASKS:
        return

    async def _run() -> None:
        await _cloud115_qr_gc_async()
        try:
            from p115client import P115Client, check_response  # type: ignore
        except Exception as e:
            st_err = {
                "ts": time.time(),
                "uid": uid,
                "token": token,
                "status": -1,
                "detail": f"p115client 导入失败：{e!r}",
                "cookie": "",
                "updated_at": time.time(),
            }
            await _cloud115_qr_write_state_async(key, st_err)
            _emit_qr_status(qid, st_err)
            return

        await _cloud115_qr_init_state(key, token, uid, qid)

        while True:
            await _cloud115_qr_gc_async()
            status, backoff = await _cloud115_qr_poll_status(key, token, qid, P115Client, check_response)

            if status in (-1, -2):
                return
            if status == 2:
                st = await _cloud115_qr_read_state_async(key)
                if st:
                    await _cloud115_qr_exchange_cookie(key, st, uid, qid, P115Client, check_response)
                return

            if backoff > 0:
                await asyncio.sleep(backoff)
            else:
                await asyncio.sleep(_CLOUD115_QR_POLL_INTERVAL_SEC)

    task = create_task_logged(_run())
    _CLOUD115_QR_TASKS[key] = task
    try:
        await task
    finally:
        _CLOUD115_QR_TASKS.pop(key, None)


def _cloud115_qr_ensure_poller(key: str, token: Dict[str, Any], uid: str, qid: str = "") -> None:
    try:
        if key in _CLOUD115_QR_TASKS and not _CLOUD115_QR_TASKS[key].done():
            return
    except (RuntimeError, KeyError):
        biz.warn_once("⚠️ 非关键异常已忽略：检查轮询任务状态失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc_info=True)
    try:
        create_task_logged(_cloud115_qr_poller(key, token, uid, qid), name="cloud115_qr_poller", log=biz)
    except RuntimeError:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：创建轮询任务失败 - 事件循环未运行（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc_info=True
        )


def allowed_apps() -> List[str]:
    return ["alipaymini", "wechatmini", "android", "ios", "tv", "harmony", "web"]


# 单一事实来源：115 扫码登录类型（UI/TG 共用）
CLOUD115_QR_APP_LABELS: Dict[str, str] = {
    "alipaymini": "支付宝生活",
    "wechatmini": "微信生活",
    "android": "Android",
    "ios": "iOS",
    "tv": "TV",
    "harmony": "Harmony",
    "web": "Web",
}


def qr_app_label(app: str) -> str:
    return CLOUD115_QR_APP_LABELS.get(str(app or "").strip().lower(), str(app or ""))


def qr_app_options() -> List[Dict[str, str]]:
    """Return options for UI rendering: [{value,label}, ...]."""
    return [{"value": a, "label": qr_app_label(a)} for a in allowed_apps()]


def normalize_app(app: str, fallback: str = "alipaymini") -> str:
    raw = str(app or "").strip().lower()
    allowed = set(allowed_apps())
    if raw in allowed:
        return raw
    alias = {"alipay": "alipaymini", "wechat": "wechatmini", "wx": "wechatmini", "mini": "wechatmini", "qrcode": "web", "qr": "web", "qandroid": "android"}
    if raw in alias and alias[raw] in allowed:
        return alias[raw]
    fb = str(fallback or "").strip().lower()
    return fb if fb in allowed else "alipaymini"


async def _test_cookie_with_cookie(*, cookie: str) -> Dict[str, Any]:
    cookie = str(cookie or "").strip()
    if not cookie:
        return {"ok": False, "detail": "CLOUD115_COOKIE 未设置"}

    return await _test_cookie_probe_result(cookie=cookie)


async def _test_cookie_probe_result(*, cookie: str) -> Dict[str, Any]:
    result = (await asyncio.gather(_test_cookie_probe(cookie=cookie), return_exceptions=True))[0]
    if isinstance(result, asyncio.CancelledError):
        raise result
    if isinstance(result, Exception):
        return {"ok": False, "detail": str(result)}
    if isinstance(result, BaseException):
        raise result
    return result


async def _test_cookie_probe(*, cookie: str) -> Dict[str, Any]:
    timeout = float(getattr(get_settings(), "CLOUD115_API_TIMEOUT_SEC", 30.0) or 30.0)
    cl = Cloud115Client(cookie, timeout=timeout)
    try:
        items = await cl.list_downpath(force_refresh=True)
        selected = next((it for it in items if bool(it.is_selected)), None)

        m = re.search(r"(?:^|;\s*)UID=([^;]+)", cookie)
        uid = m.group(1).strip() if m else ""

        return {
            "ok": True,
            "uid": uid or "<unknown>",
            "downpath_count": len(items),
            "selected": (None if selected is None else {"name": selected.name, "file_id": selected.file_id}),
        }
    finally:
        try:
            await cl.close()
        except BaseException as exc:
            if isinstance(exc, asyncio.CancelledError):
                raise
            if isinstance(exc, Exception):
                biz.warn_once(
                    "⚠️ 非关键异常已忽略：关闭 Cloud115Client 失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc_info=True
                )
            else:
                raise


async def test_cookie() -> Dict[str, Any]:
    """测试 115 Cookie 是否可用（SDK 版）"""
    settings = get_settings()
    cookie = (getattr(settings, "CLOUD115_COOKIE", "") or "").strip()
    try:
        return await _test_cookie_with_cookie(cookie=cookie)
    except Exception as e:
        return {"ok": False, "detail": str(e)}


async def sync_cookie_from_mediahelp() -> Dict[str, Any]:
    """Fetch the default MediaHelp 115 cookie and return it only after probe passes."""
    settings = get_settings()
    mediahelp_base = str(getattr(settings, "MEDIAHELP_BASE", "") or "").strip()
    mediahelp_token = str(getattr(settings, "MEDIAHELP_TOKEN", "") or "").strip()
    if not mediahelp_base:
        return {"ok": False, "detail": "MEDIAHELP_BASE 未配置"}
    if not mediahelp_token:
        return {"ok": False, "detail": "MEDIAHELP_TOKEN 未配置"}

    fetched = await mh_fetch_default_115_cookie()
    if not isinstance(fetched, dict) or not fetched.get("ok"):
        detail = fetched.get("detail") if isinstance(fetched, dict) else ""
        return {"ok": False, "detail": str(detail or "MediaHelp 115 cookie 拉取失败")}

    cookie = str(fetched.get("cookie") or "").strip()
    if not cookie:
        return {"ok": False, "detail": "MediaHelp 未返回 115 cookie"}

    probe = await _test_cookie_with_cookie(cookie=cookie)
    if not isinstance(probe, dict) or not probe.get("ok"):
        detail = probe.get("detail") if isinstance(probe, dict) else ""
        return {"ok": False, "detail": str(detail or "115 cookie 探活失败")}

    return {
        "ok": True,
        "cookie": cookie,
        "external_id": str(fetched.get("external_id") or ""),
        "account_name": str(fetched.get("account_name") or ""),
        "probe": probe,
    }


async def qrcode_start(payload: Dict[str, Any] | None) -> Dict[str, Any]:
    """创建二维码（返回 base64 PNG）并启动后台轮询。"""
    _cloud115_qr_gc()

    settings = get_settings()
    default_app = str(getattr(settings, "CLOUD115_QR_APP", "alipaymini") or "alipaymini")
    selected_app = default_app
    if isinstance(payload, dict) and payload.get("app") is not None:
        selected_app = str(payload.get("app") or "")
    selected_app = normalize_app(selected_app, fallback=default_app)

    # Best-effort persist to .env (atomic update; do NOT hot-reload).
    try:
        from core.storage import update_env_file

        await asyncio.to_thread(update_env_file, {"CLOUD115_QR_APP": selected_app}, verify=False)
    except Exception as e:
        biz.warn_once("管理后台：无法persist CLOUD115_QR_APP。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

    try:
        from p115client import P115Client, check_response  # type: ignore
    except Exception as e:
        return {"ok": False, "detail": f"p115client 导入失败：{e!r}"}

    try:
        token_resp = await asyncio.wait_for(P115Client.login_qrcode_token(app=selected_app, async_=True), timeout=10.0)
        token_resp = check_response(token_resp)
        token = (token_resp or {}).get("data") or {}
        uid = str(token.get("uid") or "").strip()
        if not uid:
            return {"ok": False, "detail": "token 接口未返回 uid"}

        png = await asyncio.wait_for(P115Client.login_qrcode(uid, app=selected_app, async_=True), timeout=10.0)

        qid = uuid.uuid4().hex
        qtoken = _cloud115_qr_pack_token(token)
        key = _cloud115_qr_key(token)

        _CLOUD115_QR_SESSIONS[qid] = {"ts": time.time(), "token": token, "uid": uid, "key": key, "app": selected_app}

        await _cloud115_qr_write_state_async(
            key,
            {
                "ts": time.time(),
                "uid": uid,
                "token": token,
                "status": 0,
                "detail": "",
                "cookie": "",
                "app": selected_app,
                "updated_at": time.time(),
            },
        )
        _cloud115_qr_ensure_poller(key, token, uid, qid)

        from core.websocket.channels import config_cloud115_qr_channel

        return {
            "ok": True,
            "qid": qid,
            "qtoken": qtoken,
            "channel": config_cloud115_qr_channel(qid),
            "app": selected_app,
            "allowed_apps": allowed_apps(),
            "png_base64": base64.b64encode(png).decode("ascii"),
        }
    except Exception as e:
        return {"ok": False, "detail": str(e)}


async def qrcode_poll(qid: str = "", qtoken: str = "") -> Dict[str, Any]:
    """轮询二维码状态（只读缓存状态）。"""
    await _cloud115_qr_gc_async()

    sess = _CLOUD115_QR_SESSIONS.get(qid) if qid else None
    token: Dict[str, Any] = {}
    uid = ""
    key = ""

    if sess:
        token = sess.get("token") or {}
        uid = str(sess.get("uid") or "").strip()
        key = str(sess.get("key") or "").strip()
    else:
        token = _cloud115_qr_unpack_token(qtoken)
        uid = str(token.get("uid") or "").strip()
        key = _cloud115_qr_key(token) if token else ""

    if not token or not uid or not key:
        return {"ok": False, "detail": "二维码会话不存在或已过期"}

    st = await _cloud115_qr_read_state_async(key)
    if not st:
        await _cloud115_qr_write_state_async(
            key,
            {
                "ts": time.time(),
                "uid": uid,
                "token": token,
                "status": 0,
                "detail": "",
                "cookie": "",
                "updated_at": time.time(),
            },
        )
        st = await _cloud115_qr_read_state_async(key)

    _cloud115_qr_ensure_poller(key, token, uid, qid)

    try:
        status_i = int(st.get("status") or 0)
    except (TypeError, ValueError):
        status_i = 0
    detail = str(st.get("detail") or "").strip()
    cookie = str(st.get("cookie") or "").strip()

    if status_i in (2, -1, -2) and qid:
        _CLOUD115_QR_SESSIONS.pop(qid, None)

    if status_i == 2 and cookie:
        return {"ok": True, "status": 2, "cookie": cookie}
    if status_i == 2 and not cookie:
        return {"ok": False, "status": 2, "detail": detail or "扫码已完成，但未获取到 cookie"}
    if status_i in (-1, -2):
        return {"ok": True, "status": status_i, "detail": detail}

    return {"ok": True, "status": status_i, "detail": detail}


def _cloud115_api_timeout(default: float = 30.0) -> float:
    try:
        return float(getattr(get_settings(), "CLOUD115_API_TIMEOUT_SEC", default) or default)
    except (TypeError, ValueError):
        return default


async def list_downpath() -> Dict[str, Any]:
    cookie = str(getattr(get_settings(), "CLOUD115_COOKIE", "") or "").strip()
    if not cookie:
        return {"ok": False, "detail": "CLOUD115_COOKIE missing", "items": []}

    timeout = _cloud115_api_timeout()
    cl = Cloud115Client(cookie, timeout=timeout)
    try:
        items = await cl.list_downpath()
        return {
            "ok": True,
            "items": [{"name": it.name, "file_id": it.file_id, "is_selected": bool(it.is_selected)} for it in items],
        }
    except Exception as e:
        biz.fail("管理后台：cloud115 downpath 失败。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。", exc_info=True, trace_id=get_trace_id())
        return {"ok": False, "detail": str(e), "items": []}
    finally:
        try:
            await cl.close()
        except Exception:
            biz.warn_once(
                "⚠️ 非关键异常已忽略：关闭 Cloud115Client 失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc_info=True
            )


class Cloud115Usecase:
    """Request-bound wrapper for cloud115 usecases.

    Some admin modules historically expected an OO API. Keep this thin wrapper
    to avoid import-time breakage while delegating to the module functions.
    """

    def __init__(self, request: Any) -> None:
        self.request = request

    async def test_cookie(self, *, cookie: str) -> Dict[str, Any]:
        return await _test_cookie_with_cookie(cookie=cookie)

    async def qrcode_start(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        return await qrcode_start(payload)

    async def qrcode_poll(self, qid: str = "", qtoken: str = "") -> Dict[str, Any]:
        return await qrcode_poll(qid=qid, qtoken=qtoken)

    async def list_downpath(self) -> Dict[str, Any]:
        return await list_downpath()
