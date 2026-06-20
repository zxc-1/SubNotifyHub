from __future__ import annotations

import asyncio
from typing import Dict, Optional

import httpx

from core.http import async_request_with_retry, get_http_client
from core.logging import get_biz_logger
from settings.retries import RetryCategory, get_retry_config
from settings.timeouts import TimeoutCategory, get_timeout

from .auth_state import get_mediahelp_state, mh_abs_url
from .config import log

biz = get_biz_logger(__name__)


def init_mediahelp_runtime(*, load_disk: bool = True, load_settings: bool = True) -> None:
    """Initialize MediaHelp runtime state (lazy, safe to call multiple times)."""
    try:
        st = get_mediahelp_state()
        st.init_runtime(load_disk=load_disk, load_settings=load_settings)
    except (OSError, IOError, ValueError) as e:
        biz.warn(
            "⚠️ MediaHelp 运行时初始化失败：无法加载 token/配置（%s）。建议检查磁盘权限与配置文件是否可读。",
            f"{type(e).__name__}: {e}",
            error=f"{type(e).__name__}: {e}",
        )


def set_mediahelp_token(token: str, *, persist: bool = True, source: str = "") -> bool:
    """Set MediaHelp Authorization token for current process.

    - persist: when True, save to disk (forward_mediahelp_state.json).
      .env persistence is handled by admin routes / persist_mediahelp_token_to_env().
    """
    try:
        st = get_mediahelp_state()
        st.init_runtime(load_disk=True, load_settings=True)
        if not token or not str(token).strip():
            return False
        st.set_token(str(token), persist=bool(persist))
        if source:
            log(f"✅ MediaHelp token 已更新（source={source}）")
        else:
            log("✅ MediaHelp token 已更新")
        return True
    except (OSError, IOError, ValueError) as e:
        biz.warn(
            "⚠️ MediaHelp token 设置失败：无法更新运行时 token（%s）。建议检查状态文件权限与磁盘可写性。",
            f"{type(e).__name__}: {e}",
            error=f"{type(e).__name__}: {e}",
        )
        return False


def persist_mediahelp_token_to_env(token: Optional[str] = None, *, source: str = "") -> bool:
    """Persist MediaHelp token into /data/.env as MEDIAHELP_TOKEN and reload settings (best-effort)."""
    try:
        st = get_mediahelp_state()
        st.init_runtime(load_disk=True, load_settings=True)

        t = str(token or (st.token or "")).strip()
        if not t:
            return False
        # Store raw token without Bearer prefix to keep UI consistent.
        raw = t.split(" ", 1)[1] if t.lower().startswith("bearer ") and " " in t else t

        from core.storage import update_env_file
        from settings.runtime import reload_settings

        ok = update_env_file({"MEDIAHELP_TOKEN": str(raw)})
        if ok:
            reload_settings()
            if source:
                log(f"📝 MediaHelp token 已同步写入 .env（source={source}）")
            else:
                log("📝 MediaHelp token 已同步写入 .env")
        else:
            if source:
                log(f"⚠️ MediaHelp token 写入 .env 失败（source={source}）")
            else:
                log("⚠️ MediaHelp token 写入 .env 失败")
        return bool(ok)
    except (OSError, IOError, ValueError, RuntimeError) as e:
        biz.warn(
            "⚠️ MediaHelp token 持久化失败：无法写入 /data/.env（%s）。建议检查磁盘权限与环境文件路径。",
            f"{type(e).__name__}: {e}",
            error=f"{type(e).__name__}: {e}",
        )
        return False


def have_token() -> bool:
    init_mediahelp_runtime(load_disk=True, load_settings=True)
    try:
        return get_mediahelp_state().have_token(strict_ttl=True)
    except (AttributeError, ValueError) as e:
        biz.warn(
            "⚠️ MediaHelp token 状态检查失败：无法判断 token 是否有效（%s）。建议检查 token 状态文件与配置加载。",
            type(e).__name__,
            error=type(e).__name__,
        )
        return False


def mediahelp_headers(with_auth: bool = True) -> Dict[str, str]:
    init_mediahelp_runtime(load_disk=True, load_settings=True)

    headers = {
        "Accept": "application/json, text/plain, */*",
        "Content-Type": "application/json;charset=utf-8",
    }
    try:
        st = get_mediahelp_state()
        if with_auth and st.have_token(strict_ttl=True) and st.token:
            headers["Authorization"] = st.token
    except (AttributeError, ValueError) as e:
        biz.warn(
            "⚠️ MediaHelp 请求头构建失败：无法附加 Authorization（%s）。建议检查 token 是否已加载。",
            type(e).__name__,
            error=type(e).__name__,
        )
        pass
    return headers


async def login_mediahelp(username: str, password: str) -> bool:
    if not username or not password:
        return False

    url = mh_abs_url("/api/v1/auth/login")
    if not (url.startswith("http://") or url.startswith("https://")):
        log("❌ MediaHelp 登录失败：MEDIAHELP_BASE 未配置或无效，无法构造登录地址。请配置 MEDIAHELP_BASE 后重试。")
        return False

    client = await get_http_client()
    retry_config = get_retry_config(RetryCategory.EXTERNAL_SERVICE)
    resp: httpx.Response | None = None
    try:
        resp = await async_request_with_retry(
            client,
            "POST",
            url,
            json={"username": username, "password": password},
            timeout=get_timeout(TimeoutCategory.MH_API),
            max_attempts=retry_config.max_retries,
            backoff=retry_config.backoff,
            log_ctx="mediahelp:login",
        )
        if resp.status_code != 200:
            biz.warn(
                "⚠️ MediaHelp 登录失败：返回状态码=%s。建议检查账号密码与 MediaHelp 服务状态。",
                resp.status_code,
                status=resp.status_code,
                body_snip=(resp.text or "")[:300],
            )
            return False
        try:
            j = resp.json()
        except Exception:
            biz.warn(
                "⚠️ MediaHelp 登录失败：响应不是合法 JSON。建议检查 MediaHelp 是否返回了 HTML/错误页或代理拦截。",
                body_snip=(resp.text or "")[:300],
            )
            return False
        token = ((j.get("data") or {}) if isinstance(j, dict) else {}).get("access_token")
        if not token:
            biz.warn(
                "⚠️ MediaHelp 登录失败：响应中缺少 access_token。建议检查 MediaHelp 接口版本与返回结构。",
                stage="mediahelp_login",
                reason="missing_access_token",
            )
            return False

        token_stored = await asyncio.to_thread(set_mediahelp_token, token, persist=True, source="mediahelp_login")
        if not token_stored:
            biz.warn(
                "⚠️ MediaHelp 登录失败：access_token 已返回但运行时 token 写入失败。建议检查状态文件权限与磁盘可写性。",
                stage="mediahelp_login",
                reason="token_store_failed",
            )
            return False
        get_mediahelp_state().set_login_credentials(username, password)
        return True
    finally:
        if resp is not None:
            try:
                await resp.aclose()
            except (OSError, IOError, RuntimeError, httpx.HTTPError) as e:
                biz.detail(
                    "ℹ️ 关闭 HTTP 响应失败：连接释放异常但不影响主流程。建议关注是否存在连接泄漏。",
                    error=type(e).__name__,
                )
                pass
