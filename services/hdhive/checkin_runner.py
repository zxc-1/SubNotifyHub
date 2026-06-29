from __future__ import annotations

import time
from typing import Any


def _success_result_message(results: list[dict[str, Any]]) -> str:
    if not results or not all(r.get("ok") is True for r in results):
        return ""
    if any(str(r.get("kind") or "") == "already" for r in results):
        return "完成（含跳过）"
    return "完成"


def checkin_all_accounts() -> list[dict[str, Any]]:
    from tg_bot.features.hdhive import checkin as feature_checkin

    accounts = feature_checkin._parse_accounts_from_settings()
    if not accounts:
        feature_checkin.biz.fail(
            "❌ HDHive 自动签到失败：未配置任何可用账号，无法执行。建议：在管理后台「账号管理」新增账号并保存（HDHIVE_ACCOUNTS）。",
            配置项="HDHIVE_ACCOUNTS",
        )
        return [
            {
                "ok": False,
                "kind": "failed",
                "message": "no_accounts_configured",
                "description": "HDHIVE_ACCOUNTS 为空或无有效账号（需要 username+password）",
                "username": "系统",
                "remark": "系统",
            }
        ]

    results: list[dict[str, Any]] = []
    for idx, acc in enumerate(accounts):
        if idx:
            time.sleep(1.2)

        with feature_checkin.biz.entry(domain="HDHive", action="自动签到", 用户=acc.username):
            try:
                result = feature_checkin.checkin_account(username=acc.username, password=acc.password)
            except Exception as exc:
                feature_checkin.biz.fail(
                    "❌ HDHive 签到异常：已记录，将继续处理下一个账号。建议：查看堆栈并检查网络/站点状态；如持续失败可临时禁用该账号。",
                    exc=exc,
                )
                result = {"ok": False, "kind": "failed", "message": type(exc).__name__}
            result_msg = _success_result_message([result])
            if result_msg:
                feature_checkin.biz.set_result("ok", result_msg)

        try:
            ts = feature_checkin._record_last_checkin(acc.username, result)
            if ts:
                result["ts"] = ts
        except Exception as exc:
            feature_checkin.biz.warn(
                "⚠️ 写入签到结果缓存失败：不影响本次签到，但后台页面可能无法展示上次签到状态。建议：检查 KV 存储/权限；如需展示请修复后重试。",
                用户=acc.username,
                错误类型=type(exc).__name__,
                exc=exc,
            )

        result["username"] = acc.username
        result["remark"] = acc.remark
        results.append(result)

    return results
