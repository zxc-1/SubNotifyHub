from __future__ import annotations

import asyncio
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Dict, Literal, Optional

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


# 登录没成的原因。只有 rejected（MediaHelp 明确拒绝）算登录失败：计入限流、发「登录失败」通知；其余都不算。
LoginFailure = Literal["rejected", "unreachable", "rate_limited", "unexpected_response", "store_failed"]

# MediaHelp 密码错回 401（401 后自动重新登录也按它判断未登录），业务错误回 400 + {code, message}（见 mediahelp_subscription_gateway），
# 403 是账号被禁用一类，都算拒绝。其它 4xx（404/405/422…）多半是 MEDIAHELP_BASE 地址或版本不对，不是账号密码的问题。
_REJECTED_STATUSES = frozenset({400, 401, 403})

# 不算登录失败的那几种，各自怎么跟人说：(发生了什么, 建议)
NOT_A_LOGIN_FAILURE_HINTS: dict[str, tuple[str, str]] = {
    "unreachable": ("MediaHelp 连不上", "检查 MediaHelp 是否在运行、MEDIAHELP_BASE 地址与网络"),
    "rate_limited": ("MediaHelp 在限流", "稍等几分钟再试"),
    "unexpected_response": ("MediaHelp 的响应不是预期的登录结果", "多半是 MEDIAHELP_BASE 地址或 MediaHelp 版本不对，确认地址指向 MediaHelp 本身"),
    "store_failed": ("MediaHelp 接受了登录，但本地写 token 失败", "检查数据目录（/data）的写权限和磁盘空间"),
}


def parse_retry_after_seconds(headers: Mapping[str, str], *, now: datetime | None = None) -> int | None:
    """读 Retry-After（秒数或 HTTP-date），向上取整成秒；没有、读不懂或不是正数时返回 None。"""
    raw = str(headers.get("retry-after") or "").strip()
    if not raw:
        return None
    try:
        seconds = float(raw)
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(raw)
        except (TypeError, ValueError, IndexError, OverflowError):
            return None
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=UTC)
        seconds = (retry_at - (now or datetime.now(UTC))).total_seconds()
    if not math.isfinite(seconds) or seconds <= 0:
        return None
    return math.ceil(seconds)


def _rate_limited_advice(retry_after_sec: int | None) -> str:
    if not retry_after_sec:
        return NOT_A_LOGIN_FAILURE_HINTS["rate_limited"][1]
    if retry_after_sec < 60:
        return f"等 {retry_after_sec} 秒后再试"
    return f"等 {math.ceil(retry_after_sec / 60)} 分钟后再试"


def not_a_login_failure_hint(failure: str, *, retry_after_sec: int | None = None) -> tuple[str, str]:
    """(发生了什么, 建议)。MediaHelp 限流且给了 Retry-After 时，建议里写出要等多久（不到一分钟写秒，否则向上取整到分钟）。"""
    what, advice = NOT_A_LOGIN_FAILURE_HINTS[failure]
    if failure == "rate_limited":
        advice = _rate_limited_advice(retry_after_sec)
    return what, advice


def classify_login_status(status_code: int) -> LoginFailure | None:
    """按 MediaHelp 登录接口的状态码定性：200 返回 None（还要看响应体），其它返回没成的原因。"""
    if status_code == 200:
        return None
    if status_code in _REJECTED_STATUSES:
        return "rejected"
    if status_code == 429:
        return "rate_limited"
    if status_code >= 500:
        return "unreachable"
    return "unexpected_response"


@dataclass(frozen=True)
class MediaHelpLoginOutcome:
    """一次 MediaHelp 登录的结论。ok=False 时 failure 说明为什么没成（见 LoginFailure）。"""

    ok: bool
    failure: LoginFailure = "rejected"
    status_code: int | None = None
    reason: str = ""
    # MediaHelp 接受登录时返回的 access_token，等 save_mediahelp_login 决定要不要保存
    token: str = field(default="", repr=False)
    # MediaHelp 限流（429）时 Retry-After 给的秒数（已向上取整）；没给或读不懂是 None
    retry_after_sec: int | None = None

    @property
    def unreachable(self) -> bool:
        return not self.ok and self.failure == "unreachable"

    @property
    def counts_as_login_failure(self) -> bool:
        """只有 MediaHelp 明确拒绝才算登录失败。"""
        return not self.ok and self.failure == "rejected"


def _warn_login_status(resp: httpx.Response, failure: LoginFailure, *, retry_after_sec: int | None = None) -> None:
    status = resp.status_code
    body_snip = (resp.text or "")[:300]
    if failure == "rejected":
        biz.warn("⚠️ MediaHelp 登录失败：MediaHelp 拒绝了登录（HTTP %s），按密码错处理。建议检查账号密码。", status, status=status, body_snip=body_snip)
        return
    what, advice = not_a_login_failure_hint(failure, retry_after_sec=retry_after_sec)
    biz.warn(
        "⚠️ MediaHelp 登录未完成：%s（HTTP %s），不是账号密码的问题，不算登录失败。建议：%s。",
        what,
        status,
        advice,
        status=status,
        body_snip=body_snip,
    )


def _parse_login_token(resp: httpx.Response) -> MediaHelpLoginOutcome:
    """HTTP 200 的登录响应：取出 access_token（放进 outcome.token，不在这里保存）。"""
    try:
        j = resp.json()
    except Exception:
        biz.warn(
            "⚠️ MediaHelp 登录未完成：响应不是 JSON，不是 MediaHelp 登录接口该回的东西，不算登录失败。"
            "建议确认 MEDIAHELP_BASE 指向 MediaHelp 本身（不是网页、代理的错误页）。",
            body_snip=(resp.text or "")[:300],
            原因="invalid_json",
        )
        return MediaHelpLoginOutcome(ok=False, failure="unexpected_response", status_code=resp.status_code, reason="invalid_json")
    token = ((j.get("data") or {}) if isinstance(j, dict) else {}).get("access_token")
    if not token:
        # MediaHelp 的响应是 {code, message, data} 信封，业务失败也可能是 HTTP 200：没有 token 按拒绝算
        biz.warn(
            "⚠️ MediaHelp 登录失败：响应里没有 access_token，按 MediaHelp 拒绝处理。建议检查账号密码；确认无误时再检查 MediaHelp 接口版本与返回结构。",
            stage="mediahelp_login",
            原因="missing_access_token",
        )
        return MediaHelpLoginOutcome(ok=False, status_code=resp.status_code, reason="missing_access_token")
    return MediaHelpLoginOutcome(ok=True, status_code=resp.status_code, token=str(token))


# 登录只重试 5xx。429 是 MediaHelp 在限流：重试只会更久（通用重试按 Retry-After 每次最多等 30 秒、重试好几轮），
# 后台「测试 MediaHelp」和 Forward / Rex 客户端会先超时；马上回「在限流、等多久」。
_LOGIN_RETRY_STATUSES: set[int] = {500, 502, 503, 504}


async def _request_login(username: str, password: str) -> MediaHelpLoginOutcome:
    """请求 MediaHelp 登录并定性，不保存任何东西；连接失败、超时照旧抛出（重试用完之后），由 request_mediahelp_login 标成 unreachable。"""
    if not username or not password:
        return MediaHelpLoginOutcome(ok=False, reason="empty_credentials")

    url = mh_abs_url("/api/v1/auth/login")
    if not (url.startswith("http://") or url.startswith("https://")):
        log("⚠️ MediaHelp 登录未完成：MEDIAHELP_BASE 未配置或无效，无法构造登录地址，不算登录失败。请配置 MEDIAHELP_BASE 后重试。")
        return MediaHelpLoginOutcome(ok=False, failure="unreachable", reason="invalid_base_url")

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
            retry_statuses=_LOGIN_RETRY_STATUSES,
            log_ctx="mediahelp:login",
        )
        failure = classify_login_status(resp.status_code)
        if failure is None:
            return _parse_login_token(resp)
        retry_after_sec = parse_retry_after_seconds(resp.headers) if failure == "rate_limited" else None
        _warn_login_status(resp, failure, retry_after_sec=retry_after_sec)
        return MediaHelpLoginOutcome(
            ok=False, failure=failure, status_code=resp.status_code, reason=f"http_{resp.status_code}", retry_after_sec=retry_after_sec
        )
    finally:
        if resp is not None:
            try:
                await resp.aclose()
            except (OSError, IOError, RuntimeError, httpx.HTTPError) as e:
                biz.detail(
                    "ℹ️ 关闭 HTTP 响应失败：连接释放异常但不影响主流程。建议关注是否存在连接泄漏。",
                    error=type(e).__name__,
                )


async def request_mediahelp_login(username: str, password: str) -> MediaHelpLoginOutcome:
    """用这对账号密码请求 MediaHelp 登录，只看结论，不写 token、不改凭据（要保存另调 save_mediahelp_login）。

    连接失败、超时不抛出，标成 unreachable；调用方据 outcome.failure 区分「密码错」和其它没成的原因。
    """
    try:
        return await _request_login(username, password)
    except (httpx.RequestError, TimeoutError) as e:
        biz.warn(
            "⚠️ MediaHelp 登录未完成：连不上 MediaHelp（%s），不是账号密码的问题。建议检查 MediaHelp 是否在运行、MEDIAHELP_BASE 地址与网络。",
            type(e).__name__,
            error=type(e).__name__,
        )
        return MediaHelpLoginOutcome(ok=False, failure="unreachable", reason=type(e).__name__)


async def save_mediahelp_login(outcome: MediaHelpLoginOutcome, username: str, password: str) -> MediaHelpLoginOutcome:
    """MediaHelp 接受了登录：写入它返回的 token，并记下这对账号密码供 401 后自动重新登录用。

    本地写 token 失败返回 failure=store_failed（不算登录失败），这时凭据也不改。
    """
    if not outcome.ok:
        return outcome
    token_stored = await asyncio.to_thread(set_mediahelp_token, outcome.token, persist=True, source="mediahelp_login")
    if not token_stored:
        biz.warn(
            "⚠️ MediaHelp 登录未完成：MediaHelp 接受了登录，但本地写 token 失败，不算登录失败。建议检查数据目录（/data）的写权限与磁盘空间。",
            stage="mediahelp_login",
            原因="token_store_failed",
        )
        return MediaHelpLoginOutcome(ok=False, failure="store_failed", status_code=outcome.status_code, reason="token_store_failed")
    get_mediahelp_state().set_login_credentials(username, password)
    return MediaHelpLoginOutcome(ok=True, status_code=outcome.status_code)


async def login_mediahelp_outcome(username: str, password: str) -> MediaHelpLoginOutcome:
    """请求 MediaHelp 登录，接受了就保存；连接失败、超时也不抛出，标成 unreachable（401 后自动重新登录改用 relogin_mediahelp）。"""
    return await save_mediahelp_login(await request_mediahelp_login(username, password), username, password)


async def relogin_mediahelp(username: str, password: str) -> MediaHelpLoginOutcome:
    """401 后自动重新登录：请求 MediaHelp 登录，接受了就保存（账号密码本来就是绑定的那一对）。

    连接失败、超时（重试用完之后）照样抛出，和原请求连不上一样交给调用方处理：调用方（订阅执行、订阅列表刷新、
    后台「测试 MediaHelp」……）据此报「连不上 / 执行失败」，不会把它当成一个普通的 401（例如报成执行成功、清空订阅缓存）。
    """
    try:
        outcome = await _request_login(username, password)
    except (httpx.RequestError, TimeoutError) as e:
        biz.warn(
            "⚠️ MediaHelp 返回 401 后自动重新登录没完成：连不上 MediaHelp（%s），不是密码错，没有发「登录失败」通知，这次请求按连不上处理。"
            "建议：检查 MediaHelp 是否在运行、MEDIAHELP_BASE 地址与网络；恢复后下一次请求会自动重新登录。",
            type(e).__name__,
            原因=type(e).__name__,
        )
        raise
    return await save_mediahelp_login(outcome, username, password)


def warn_relogin_not_done(outcome: MediaHelpLoginOutcome) -> None:
    """401 后自动重新登录没成、但不是密码错（MediaHelp 5xx、限流、响应不对、本地写 token 失败）：只记一条说明，不发「登录失败」通知。"""
    what, advice = not_a_login_failure_hint(outcome.failure, retry_after_sec=outcome.retry_after_sec)
    biz.warn(
        "⚠️ MediaHelp 返回 401 后自动重新登录没完成：%s（%s），不是密码错，没有发「登录失败」通知，这次请求按原来的 401 返回。"
        "建议：%s；恢复后下一次请求会自动重新登录。",
        what,
        outcome.reason,
        advice,
        原因=outcome.reason,
        status_code=outcome.status_code,
    )
