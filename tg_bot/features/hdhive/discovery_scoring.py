from __future__ import annotations


def score_checkin_context(ctx: str) -> int:
    score = 0
    if "[false]" in ctx:
        score += 8
    if "每日签到" in ctx:
        score += 6
    if "签到" in ctx:
        score += 4

    low = (ctx or "").lower()
    if "signin" in low or "sign_in" in low:
        score += 3
    if "checkin" in low or "check-in" in low:
        score += 3
    if "/user/dashboard" in low or "dashboard" in low:
        score += 1
    if "signin_days_total" in low:
        score += 2

    return score


def score_login_context(ctx: str) -> int:
    score = 0
    low = (ctx or "").lower()

    if '"username"' in low:
        score += 6
    if '"password"' in low:
        score += 6

    if "/login" in low:
        score += 5
    if "redirect" in low:
        score += 3
    if "signin" in low or "sign_in" in low:
        score += 2
    if "auth" in low or "credential" in low:
        score += 1

    return score


def score_resource_unlock_context(ctx: str) -> int:
    score = 0
    low = (ctx or "").lower()

    if "full_url" in low:
        score += 10
    if "access_code" in low:
        score += 8
    if "already_owned" in low:
        score += 6

    if "unlock" in low:
        score += 6
    if "resource" in low and "unlock" in low:
        score += 2
    if "资源解锁" in ctx:
        score += 6
    if "解锁成功" in ctx:
        score += 4

    return score


def score_resource_encrypt_context(ctx: str) -> int:
    score = 0
    low = (ctx or "").lower()

    if "utctimestamp" in low:
        score += 10
    if "encrypt" in low:
        score += 6
    if "cipher" in low:
        score += 2
    if "go-api" in low or "go_api" in low:
        score += 3
    if "customer/resources" in low:
        score += 2
    if '"slug"' in low:
        score += 2
    if "query" in low:
        score += 1

    return score


def score_resource_decrypt_context(ctx: str) -> int:
    score = 0
    low = (ctx or "").lower()

    if "decrypt" in low:
        score += 6
    if "access_code" in low:
        score += 4
    if "full_url" in low:
        score += 4
    if "already_owned" in low:
        score += 2

    return score


def score_resource_url_context(ctx: str) -> int:
    score = 0
    low = (ctx or "").lower()

    if "full_url" in low:
        score += 10
    if "access_code" in low:
        score += 8
    if '"url"' in low or " url" in low:
        score += 4
    if "copy" in low or "clipboard" in low:
        score += 4
    if "link" in low:
        score += 3
    if "资源链接" in (ctx or ""):
        score += 6
    if "复制" in (ctx or ""):
        score += 3

    if "unlock" in low or "解锁" in (ctx or ""):
        score -= 4
    if "already_owned" in low:
        score -= 2

    if "utctimestamp" in low:
        score -= 10
    if "encrypt" in low or "decrypt" in low:
        score -= 6

    return score
