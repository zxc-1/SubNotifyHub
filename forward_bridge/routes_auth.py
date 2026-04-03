from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from core.logging import get_biz_logger

from .config import get_forward_bridge_enabled, get_mediahelp_base, log, verify_forward_token
from .http_client import login_mediahelp, persist_mediahelp_token_to_env
from .notifications import notify_mediahelp
from .presenters import build_forward_response
from .subscriptions_core import refresh_sub_cache

auth_router = APIRouter()
biz = get_biz_logger(__name__)


def ensure_enabled() -> None:
    """FastAPI dependency: reject requests when forward-bridge is disabled."""
    if not bool(get_forward_bridge_enabled()):
        raise HTTPException(status_code=503, detail="forward bridge disabled")


async def handle_login_access_token(request: Request):
    """
    Forward 配置页 “测试链接”：POST username/password 过来。
    这里帮它去 MediaHelp 登录，并缓存 token。
    """
    form = await request.form()
    username = (form.get("username") or "").strip()
    password = (form.get("password") or "").strip()
    with biz.entry(domain="转发桥", action="测试登录", group_title="转发桥 测试登录", username=username):
        biz.step("▶️ 解析登录表单：读取 Forward 提交的用户名/密码。失败将返回 422。", i=1, total=4, username=username)
        log(f"📩 Forward 登录: username={username}")
        base = get_mediahelp_base()
        if not base:
            biz.fail(
                "❌ Forward 测试登录失败：未配置 MEDIAHELP_BASE，无法连接 MediaHelp。请配置 MEDIAHELP_BASE 后重试。",
                code="MEDIAHELP_BASE_MISSING",
            )
            log("⚠️ MEDIAHELP_BASE missing (forward-bridge enabled)")
            raise HTTPException(
                status_code=503,
                detail="MEDIAHELP_BASE is not set (forward-bridge enabled)",
            )

        if not username or not password:
            biz.warn(
                "⚠️ Forward 测试登录已拒绝：用户名或密码为空。请在 Forward 配置页填写完整账号信息后重试。",
                code="USERNAME_OR_PASSWORD_EMPTY",
            )
            return JSONResponse(build_forward_response(False, "username or password empty", code="USERNAME_OR_PASSWORD_EMPTY"), status_code=422)

        biz.step("▶️ 调用 MediaHelp 登录：向 MediaHelp 发起登录请求并缓存 token。失败将返回 401。", i=2, total=4, username=username)
        ok = await login_mediahelp(username, password)
        if not ok:
            biz.fail(
                "❌ Forward 测试登录失败：MediaHelp 登录未通过（用户名=%s）。建议检查账号密码与 MediaHelp 服务状态。",
                username,
                username=username,
                status_code=401,
            )
            try:
                await notify_mediahelp(
                    "mediahelp_login_failed",
                    {
                        "username": username,
                        "status_code": 401,
                        "reason": "login to MediaHelp failed",
                        "login_via": "forward",
                        "source_tag": "Forward 客户端",
                    },
                )
            except (ValueError, TypeError, KeyError) as e:
                biz.warn(
                    "⚠️ 登录失败通知发送失败：无法通知 MediaHelp（%s）。建议检查通知配置/网络连通性。",
                    type(e).__name__,
                    reason=type(e).__name__,
                )
            return JSONResponse(build_forward_response(False, "login to MediaHelp failed", code="MEDIAHELP_LOGIN_FAILED"), status_code=401)

        biz.ok(
            "✅ Forward 测试登录成功：已通过 MediaHelp 登录并更新 token（用户名=%s）。无需操作。",
            username,
            username=username,
        )
        try:
            await notify_mediahelp(
                "mediahelp_login_success",
                {"username": username, "login_via": "forward", "source_tag": "Forward 客户端"},
            )
        except (ValueError, TypeError, KeyError) as e:
            biz.warn(
                "⚠️ 登录成功通知发送失败：无法通知 MediaHelp（%s）。建议检查通知配置/网络连通性。",
                type(e).__name__,
                reason=type(e).__name__,
            )

        biz.step("▶️ 持久化 token：将 MediaHelp token 写入 .env 供其它模块复用。失败不影响本次登录。", i=3, total=4)
        try:
            await asyncio.to_thread(persist_mediahelp_token_to_env, source="forward_test_login")
            biz.ok("✅ token 已持久化：MediaHelp token 已同步写入 .env 并热更新配置。无需操作。")
        except Exception as e:
            biz.warn(
                "⚠️ token 持久化失败：无法写入 .env（%s）。建议检查 /data/.env 权限与磁盘可写性。",
                f"{type(e).__name__}: {e}",
                err=f"{type(e).__name__}: {e}",
            )
            biz.warn_once("Forward：persist mediahelp token to env 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

        biz.step("▶️ 刷新订阅缓存：强制刷新订阅快照供 Forward 查询接口使用。失败将退化为旧缓存。", i=4, total=4, force=True)
        await refresh_sub_cache(force=True)
        biz.ok("✅ 订阅缓存已刷新：已刷新订阅快照，后续查询将使用最新数据。无需操作。")

        return JSONResponse(
            {
                "access_token": "forward-mediahelp-bridge",
                "token_type": "bearer",
                "ok": True,
                "msg": "ok",
                "data": {},
            },
            status_code=200,
        )


@auth_router.post(
    "/api/v1/login/access-token",
    dependencies=[Depends(ensure_enabled), Depends(verify_forward_token)],
)
async def login_access_token(request: Request):
    return await handle_login_access_token(request)
