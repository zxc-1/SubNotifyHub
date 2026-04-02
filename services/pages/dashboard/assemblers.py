from __future__ import annotations


def build_service_label(*, configured: bool, ok: bool, latency_ms: int = 0, err: str = "") -> tuple[str, str]:
    if not configured:
        return "未配置", ""
    if ok:
        return (f"OK {int(latency_ms)}ms", "") if latency_ms else ("OK", "")
    error = str(err or "").strip()
    if error.startswith("http_"):
        error = error.replace("http_", "HTTP ")
    if error == "unauthorized":
        error = "未授权/过期"
    if error == "no_response":
        error = "无响应"
    if error == "token_missing":
        error = "待刷新"
    if len(error) > 20:
        error = error[:20] + "…"
    return (f"FAIL: {error}", str(err or "")) if error else ("FAIL", str(err or ""))
