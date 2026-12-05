"""Offer admitted 115 shares to the configured native Bot action."""

from urllib.parse import urlsplit

from application.usecases.subscription_entrypoints import get_native_subscription_backend, native_selected
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.share_links import account_share_credential
from services.media_workflows.library.recognition import recognition_hints


def _native_share_urls(other):
    """Pick the other links that are account-bound Quark, UC or Cloud189 shares."""
    native = []
    for url in other:
        try:
            if account_share_credential(url, None):
                native.append(url)
        except MediaWorkflowError:
            continue
    return native


async def admit_message(parsed, *, chat_id, user_id, message_id, update_id):
    if parsed.get("kind") not in {"share", "url_sets", "share_need_tmdb"}:
        return False
    urls = parsed.get("share_urls") or ([parsed["share_url"]] if parsed.get("share_url") else [])
    other = parsed.get("http_other_urls") or []
    if not (urls or other) or not native_selected():
        return False
    native = _native_share_urls(other)
    urls = [*urls, *native]
    if not urls:
        return False
    hints = {key: parsed[key] for key in ("tmdb_id", "season", "media_type", "hint_text") if parsed.get(key) is not None}
    identity_urls = []
    for url in other:
        if urlsplit(url).hostname not in {"themoviedb.org", "www.themoviedb.org"}:
            continue
        observed = recognition_hints(hint_text=url)
        if not observed.get("tmdb_id"):
            continue
        if any(hints.get(key) is not None and hints[key] != observed[key] for key in ("tmdb_id", "media_type")):
            raise MediaWorkflowError("VALIDATION_ERROR", "消息中的 TMDB 身份互相冲突")
        hints.update({key: observed[key] for key in ("tmdb_id", "media_type")})
        identity_urls.append(url)
    jobs = await get_native_subscription_backend().bot_organization.admit(
        chat_id=chat_id,
        user_id=user_id,
        message_id=message_id,
        update_id=update_id,
        urls=urls,
        **hints,
    )
    if jobs and parsed.get("kind") == "url_sets":
        parsed["share_urls"] = []
        parsed["http_other_urls"] = [url for url in other if url not in native and url not in identity_urls]
        if any(parsed.get(field) for field in ("telegra_urls", "offline_urls", "hdhive_urls", "http_other_urls")):
            return False
    return bool(jobs)
