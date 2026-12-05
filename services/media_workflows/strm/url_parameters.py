"""Freeze URL aliases with the issued capability, never use them as authorization."""

import hashlib
import hmac
import re
from urllib.parse import urlencode

from domain.media_workflows.errors import MediaWorkflowError

DEFAULT_PARAMETERS = {
    "file_id": "fileId",
    "account": "account",
    "share_code": "shareCode",
    "password": "password",
    "file_name": "fileName",
    "share_id": "shareId",
    "target_folder": "targetFolder",
}
_RESERVED = {"grant", "token", "user_id", "device_id"}


def validate_parameters(parameters):
    if set(parameters) - DEFAULT_PARAMETERS.keys():
        raise ValueError("unknown STRM URL field")
    names = {**DEFAULT_PARAMETERS, **parameters}
    if len(set(names.values())) != len(names) or any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", value) or value in _RESERVED for value in names.values()):
        raise ValueError("STRM URL parameter names must be unique and cannot replace authorization fields")
    return {key: value for key, value in parameters.items() if value != DEFAULT_PARAMETERS[key]}


def source_query(parameters, values):
    names = {**DEFAULT_PARAMETERS, **parameters}
    return {names[key]: str(value) for key, value in values.items() if key in names and value is not None and value != ""}


def playback_url(base, identity, grant, token, query=None):
    return base.rstrip("/") + "/media/play/" + identity + "?" + urlencode({"grant": grant, "token": token, **dict(sorted((query or {}).items()))})


def validate_query(params, expected):
    pairs = list(params.multi_items())
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise MediaWorkflowError("PLAYBACK_FORBIDDEN", "播放参数重复")
    for name, value in expected.items():
        if name in fields and not hmac.compare_digest(fields[name].encode(), str(value).encode()):
            raise MediaWorkflowError("PLAYBACK_FORBIDDEN", "播放来源参数不匹配")
    # Metadata is optional for existing players; supplied source fields must be recognized.
    if fields.keys() - expected.keys() - _RESERVED:
        raise MediaWorkflowError("PLAYBACK_FORBIDDEN", "播放来源参数未授权")


async def validate_request(runtime, identity, grant, token, params):
    if identity.startswith("share_"):
        row = await runtime.db.fetchone(
            "SELECT token_ref,token_hash FROM mw_share_play_sources WHERE source_id=? AND grant_id=? AND revoked_at_ms IS NULL", (identity, grant)
        )
        if row is None or not hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(), row["token_hash"]):
            raise MediaWorkflowError("PLAYBACK_FORBIDDEN", "播放授权无效")
        reference = row["token_ref"]
    else:
        await runtime.grants.validate(identity, grant, token)
        row = await runtime.db.fetchone("SELECT secret_ref FROM mw_playback_grants WHERE artifact_id=? AND grant_id=?", (identity, grant))
        reference = row["secret_ref"]
    secret = await runtime.secrets.get(reference, purpose="playback_grant", owner_ref=identity, now_ms=runtime.jobs.clock())
    validate_query(params, {**secret.get("url_query", {}), **secret.get("private_url_hints", {})})
