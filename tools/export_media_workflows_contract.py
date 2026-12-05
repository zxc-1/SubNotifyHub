"""Export the mounted native media API and model-validated examples."""

import argparse
import json
from collections.abc import Iterable
from copy import deepcopy
from pathlib import Path
from urllib.parse import unquote

from fastapi import FastAPI
from fastapi.routing import APIRoute
from pydantic import ValidationError

_PREFIXES = ("/api/media/", "/media/play/")
_METHODS = frozenset({"get", "put", "post", "delete", "options", "head", "patch", "trace"})
_COOKIE = "AdminSession"


def build_contract_app() -> FastAPI:
    """Mount the production routers without startup migrations or lifespan I/O."""
    from admin.routes import router as admin_router
    from api.router import build_api_router

    app = FastAPI(title="SubNotifyHub Native Media Backend", version="1")
    app.include_router(admin_router)
    app.include_router(build_api_router())
    return app


def _walk(value: object) -> Iterable[dict]:
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item)


def _parts(reference: str) -> tuple[str, ...]:
    if not reference.startswith("#/"):
        raise ValueError("The native contract must be self-contained")
    return tuple(part.replace("~1", "/").replace("~0", "~") for part in unquote(reference[2:]).split("/"))


def _resolve(document: dict, reference: str) -> object:
    value = document
    try:
        for part in _parts(reference):
            value = value[int(part)] if isinstance(value, list) else value[part]
    except (KeyError, IndexError, TypeError, ValueError):
        raise ValueError(f"Native OpenAPI reference is not resolvable: {reference}") from None
    return value


def _uses_admin_cookie(route: APIRoute) -> bool:
    from admin.routes_base import get_admin_user

    pending = list(route.dependant.dependencies)
    while pending:
        item = pending.pop()
        if item.call is get_admin_user:
            return True
        pending.extend(item.dependencies)
    return False


def _cookie_name(app: FastAPI) -> str:
    from settings.admin import AdminSettings

    configured = getattr(getattr(app.state, "settings", None), "ADMIN_SESSION_COOKIE_NAME", None)
    return configured or AdminSettings.ADMIN_SESSION_COOKIE_NAME


def _components(original: dict, trimmed: dict) -> dict:
    available = original.get("components", {})
    used = {}
    queued = list(_walk(trimmed))
    while queued:
        node = queued.pop()
        needed = []
        if ref := node.get("$ref"):
            parts = _parts(ref)
            if len(parts) >= 3 and parts[0] == "components":
                needed.append((parts[1], parts[2]))
            _resolve(original, ref)
        for requirement in node.get("security", ()) if isinstance(node.get("security"), list) else ():
            needed.extend(("securitySchemes", name) for name in requirement)
        for category, name in needed:
            if name in used.get(category, {}):
                continue
            try:
                definition = available[category][name]
            except KeyError:
                raise ValueError(f"Missing native OpenAPI component: {category}/{name}") from None
            used.setdefault(category, {})[name] = deepcopy(definition)
            queued.extend(_walk(definition))
    return used


def _validate_fields(fields, values: dict, *, where: str) -> None:
    provided = {key.casefold(): value for key, value in values.items()} if where == "headers" else values
    for field in fields:
        key = field.alias.casefold() if where == "headers" else field.alias
        if key not in provided:
            if field.required:
                raise ValueError(f"Example request is missing {where} field {field.alias}")
            continue
        _, errors = field.validate(provided[key], {}, loc=(where, field.alias))
        if errors:
            raise ValueError(f"Invalid example request {where}: {field.alias}")


def _validate_stream(value: object) -> None:
    from admin.media_workflows_models import EventView

    if not isinstance(value, str) or not value.endswith("\n\n"):
        raise ValueError("Invalid example event stream frame")
    try:
        fields = dict(line.split(": ", 1) for line in value.strip().splitlines())
        payload = EventView.model_validate_json(fields["data"])
        if fields.get("id") != str(payload.event_id) or fields.get("event") != payload.event_type:
            raise ValueError
    except (ValidationError, ValueError, KeyError):
        raise ValueError("Invalid example event payload or event ID") from None


def _validate_request(route: APIRoute, request: dict, method: str, path: str) -> None:
    for where, fields in (
        ("headers", route.dependant.header_params),
        ("path_parameters", route.dependant.path_params),
        ("query", route.dependant.query_params),
    ):
        _validate_fields(fields, request.get(where, {}), where=where)
    if route.body_field:
        _, errors = route.body_field.validate(request.get("body"), {}, loc=("body",))
        if errors:
            raise ValueError(f"Invalid example request body for {method} {path}")
    elif "body" in request:
        raise ValueError(f"Unexpected example request body for {method} {path}")


def _validate_example(example: dict, routes: dict, schema: dict) -> None:
    method, path = example["method"].lower(), example["path"]
    route = routes.get((path, method))
    if route is None:
        raise ValueError(f"Example operation is not in the native contract: {method} {path}")
    operation = schema["paths"][path][method]
    status = str(example["status"])
    if status not in operation.get("responses", {}):
        raise ValueError(f"Example status {status} is not declared by {method} {path}")
    request = example.get("request", {})
    _validate_request(route, request, method, path)
    _validate_response(example, route, request, operation, status)


def _validate_response(example: dict, route: APIRoute, request: dict, operation: dict, status: str) -> None:
    method, path = example["method"].lower(), example["path"]
    media_type = example.get("content_type")
    response = operation["responses"][status]
    if media_type is not None and media_type not in response.get("content", {}):
        raise ValueError(f"Example media type does not match {method} {path}")
    if media_type == "application/json":
        field = route.response_fields.get(int(status)) or route.response_field
        if field is None:
            raise ValueError(f"Example response has no actual Pydantic model for {method} {path}")
        body = example.get("response")
        parsed, errors = field.validate(body, {}, loc=("response",))
        if errors or getattr(parsed, "success", False) != (int(status) < 400) or int(status) >= 400 and getattr(parsed, "error", None) is None:
            raise ValueError(f"Invalid example response body for {method} {path}")
    elif media_type == "text/event-stream":
        _validate_stream(example.get("response"))
    elif path.startswith("/media/play/"):
        from integrations.media_workflows.playback_http import validate_range

        headers = {key.casefold(): value for key, value in request.get("headers", {}).items()}
        validate_range(headers.get("range"))
        if example.get("response") is not None:
            raise ValueError("Playback examples describe headers only")
    elif example.get("response") is not None:
        raise ValueError("Example response body has no declared media type")


def export_media_contract(app: FastAPI, examples: list[dict]) -> tuple[dict, list[dict]]:
    original = deepcopy(app.openapi())
    paths = {path: item for path, item in original["paths"].items() if path.startswith(_PREFIXES)}
    if not paths:
        raise ValueError("No native media routes are registered")
    native = {key: original[key] for key in ("openapi", "info", "servers", "security", "jsonSchemaDialect") if key in original}
    native["paths"] = paths
    routes = {
        (route.path_format, method.lower()): route
        for route in app.routes
        if isinstance(route, APIRoute) and route.path_format in paths
        for method in route.methods or ()
        if method.lower() in _METHODS
    }
    for (path, method), route in routes.items():
        operation = paths[path].get(method)
        if operation is None:
            continue
        if _uses_admin_cookie(route):
            original.setdefault("components", {}).setdefault("securitySchemes", {}).setdefault(
                _COOKIE,
                {"type": "apiKey", "in": "cookie", "name": _cookie_name(app)},
            )
            operation.setdefault("security", [{_COOKIE: []}])

    used_tags = {tag for node in _walk(paths) for tag in node.get("tags", ()) if isinstance(tag, str)}
    if tags := [tag for tag in original.get("tags", ()) if tag["name"] in used_tags]:
        native["tags"] = tags
    native["components"] = _components(original, native)
    for node in _walk(native):
        if ref := node.get("$ref"):
            _resolve(native, ref)
    for example in examples:
        _validate_example(example, routes, native)
    return native, deepcopy(examples)


def _completed_strm_job(timestamp: str, trace: dict) -> dict:
    return {
        "job_id": "example-job",
        "parent_job_id": None,
        "task_name": "示例媒体任务",
        "task_type": "strm",
        "kind": "strm.generate",
        "subject_ref": "example-profile",
        "state": "succeeded",
        "context": trace,
        "revision": 4,
        "attempt_no": 1,
        "priority": 50,
        "created_at": timestamp,
        "updated_at": "2026-11-28T08:00:01Z",
        "available_at": timestamp,
        "started_at": timestamp,
        "finished_at": "2026-11-28T08:00:01Z",
        "active_duration_ms": 1000,
        "wall_duration_ms": 1000,
        "timeout_seconds": 600,
        "cancel_requested_at": None,
        "result": {"changed": 1},
        "error": None,
        "effects": {"verified_files": 1, "committed_artifacts": 1, "unknown_operations": 0},
        "actions": {"cancel": False, "retry": False, "resume": False, "reprioritize": False},
        "postprocess": {
            "emby_refresh": [{"event_id": "example-refresh", "revision": 3, "state": "sent", "counts": {"sent": 1}, "actions": {"retry": False}}],
            "notify": [{"event_id": "example-notify", "revision": 3, "state": "unknown", "counts": {"unknown": 1}, "actions": {"retry": False}}],
        },
    }


def _strm_task_examples(envelope: dict, completed_strm_job: dict) -> list[dict]:
    from services.media_workflows.strm.task_models import StrmTaskDefinition, TaskMapping

    strm_task = StrmTaskDefinition(
        name="电影 STRM",
        binding_id="example-115",
        base_url="https://media.example.test",
        path_mappings=[TaskMapping(mapping_id="movies", cloud_root_id="42", output_root="/media/strm/Movies")],
    ).model_dump(mode="json")
    strm_task_id = "example-strm-task"
    strm_run = completed_strm_job | {
        "job_id": "example-strm-run",
        "kind": "strm.task",
        "subject_ref": strm_task_id,
        "task_name": strm_task["name"],
        "result": {
            "mappings": [{"mapping_id": "movies", "job_id": completed_strm_job["job_id"], "state": "succeeded", "result": {"changed": 1}, "error": None}],
            "changed": 1,
            "removed": 0,
            "conflicts": [],
        },
    }
    return [
        {
            "name": "strm-task-definition",
            "path": "/api/media/strm-tasks",
            "method": "post",
            "status": 201,
            "content_type": "application/json",
            "request": {"headers": {"Idempotency-Key": "strm-task-example"}, "body": strm_task},
            "response": envelope
            | {
                "data": {
                    **strm_task,
                    "task_id": strm_task_id,
                    "revision": 1,
                    "archived": False,
                    "next_run_at_ms": None,
                    "last_job_id": None,
                    "last_state": None,
                }
            },
        },
        {
            "name": "strm-task-history",
            "path": "/api/media/strm-tasks/{task_id}/history",
            "method": "get",
            "status": 200,
            "content_type": "application/json",
            "request": {"path_parameters": {"task_id": strm_task_id}, "query": {"limit": 1}},
            "response": envelope | {"data": {"items": [strm_run], "next_cursor": None, "total": None}},
        },
    ]


def _emby_and_notification_examples(envelope: dict) -> list[dict]:
    return [
        {
            "name": "emby-sync-items",
            "path": "/api/media/emby/server/sync-items",
            "method": "post",
            "status": 200,
            "content_type": "application/json",
            "request": {
                "headers": {"Idempotency-Key": "emby-sync-example"},
                "body": {"expected_revision": 1},
            },
            "response": envelope | {"data": {"server_id": "example-emby", "scanned": 8, "observed": 3}},
        },
        {
            "name": "emby-reconcile-deletion",
            "path": "/api/media/emby/server/deletions/{job_id}/reconcile",
            "method": "post",
            "status": 202,
            "content_type": "application/json",
            "request": {
                "path_parameters": {"job_id": "example-emby-delete"},
                "headers": {"Idempotency-Key": "emby-reconcile-example"},
                "body": {"expected_revision": 4},
            },
            "response": envelope | {"data": {"job_id": "example-emby-delete", "state": "reconciling", "revision": 5, "attempt_no": 1, "created": False}},
        },
        {
            "name": "notification-status",
            "path": "/api/media/config-tools/notifications/status",
            "method": "get",
            "status": 200,
            "content_type": "application/json",
            "response": envelope | {"data": {"telegram": {"enabled": True, "configured": False, "state": "unconfigured"}}},
        },
    ]


def _telegram_command_examples(envelope: dict) -> list[dict]:
    from services.media_workflows.telegram_command_models import TelegramCommandDefinition

    command = TelegramCommandDefinition(name="每日状态", bot_username="example_bot", command="/status", cron="0 9 * * *").model_dump(mode="json")
    return [
        {
            "name": "telegram-command-definition",
            "path": "/api/media/telegram-command-tasks",
            "method": "post",
            "status": 201,
            "content_type": "application/json",
            "request": {"headers": {"Idempotency-Key": "command-definition-example"}, "body": command},
            "response": envelope
            | {"data": {**command, "task_id": "example-command", "revision": 1, "archived": False, "next_run_at": "2026-11-29T01:00:00.000Z"}},
        },
        {
            "name": "telegram-command-review",
            "path": "/api/media/telegram-command-tasks/{task_id}/runs/{job_id}/resolve",
            "method": "post",
            "status": 202,
            "content_type": "application/json",
            "request": {
                "path_parameters": {"task_id": "example-command", "job_id": "example-job"},
                "headers": {"Idempotency-Key": "command-review-example"},
                "body": {
                    "expected_revision": 4,
                    "resolution": "reply_received",
                    "sent_message_id": 100,
                    "response_received": "完成",
                    "reason": "已在机器人会话核验消息和回复",
                },
            },
            "response": envelope | {"data": {"job_id": "example-job", "state": "succeeded", "attempt_no": 1, "revision": 5, "created": False}},
        },
    ]


def _capability_and_default_examples(envelope: dict) -> list[dict]:
    from application.usecases.media_workflows.subscriptions import SubscriptionPolicy
    from services.media_workflows.capabilities import build_capabilities
    from services.media_workflows.config import OrganizationConfig, SubscriptionCleanupConfig

    disabled_features = build_capabilities(False, False, frozenset(), {"runtime": "MEDIA_WORKFLOWS_DISABLED"})
    return [
        {
            "name": "capabilities-with-native-disabled",
            "path": "/api/media/capabilities",
            "method": "get",
            "status": 200,
            "content_type": "application/json",
            "response": envelope
            | {
                "data": {
                    "enabled": False,
                    "contract_version": "1",
                    "subscription_backend": "mediahelp",
                    "backend_instance_id": None,
                    "owner_key": "library:default",
                    "features": disabled_features,
                    "search_sources": {},
                    "source_providers": [],
                    "target_bindings": [],
                    "limits": {"max_page_size": 200},
                }
            },
        },
        {
            "name": "subscription-form-defaults",
            "path": "/api/media/subscription-defaults",
            "method": "get",
            "status": 200,
            "content_type": "application/json",
            "response": envelope
            | {
                "data": {
                    "revision": 3,
                    "target": {"binding_id": "example-115", "root_id": "42"},
                    "policy": SubscriptionPolicy(search_sources=["tg_public", "pansou"]).model_dump(mode="json"),
                    "schedule": {"enabled": False, "cron": "0 */6 * * *", "timezone": "Asia/Shanghai"},
                    "cleanup": SubscriptionCleanupConfig(upgrade_accounts={"example-115": True}).model_dump(mode="json"),
                    "organization": OrganizationConfig().model_dump(mode="json"),
                }
            },
        },
    ]


def _job_examples(envelope: dict, completed_strm_job: dict) -> list[dict]:
    cancellation = {
        "path": "/api/media/jobs/{job_id}/cancel",
        "method": "post",
        "content_type": "application/json",
        "request": {"path_parameters": {"job_id": "example-job"}, "headers": {"Idempotency-Key": "example-unique-key"}, "body": {"expected_revision": 4}},
    }
    return [
        {
            **cancellation,
            "name": "accepted-job-cancellation",
            "status": 202,
            "response": envelope
            | {
                "data": {
                    "job_id": "example-job",
                    "state": "cancel_requested",
                    "attempt_no": 1,
                    "revision": 5,
                    "created": False,
                }
            },
        },
        {
            **cancellation,
            "name": "revision-conflict",
            "status": 409,
            "response": envelope
            | {
                "success": False,
                "data": None,
                "error": {
                    "code": "REVISION_CONFLICT",
                    "message": "The job revision changed.",
                    "details": {"current_revision": 5, "retryable": False},
                },
            },
        },
        {
            "name": "empty-filtered-job-page",
            "path": "/api/media/jobs",
            "method": "get",
            "status": 200,
            "content_type": "application/json",
            "request": {"query": {"view": "queue", "limit": 50}},
            "response": envelope | {"data": {"items": [], "next_cursor": None, "total": None, "event_cursor": 42}},
        },
        {
            "name": "job-postprocess-receipts",
            "path": "/api/media/jobs/{job_id}",
            "method": "get",
            "status": 200,
            "content_type": "application/json",
            "request": {"path_parameters": {"job_id": "example-job"}},
            "response": envelope | {"data": completed_strm_job},
        },
    ]


def _import_examples(envelope: dict) -> list[dict]:
    return [
        {
            "name": "legacy-import-field-report",
            "path": "/api/media/imports/{import_id}",
            "method": "get",
            "status": 200,
            "content_type": "application/json",
            "request": {"path_parameters": {"import_id": "example-import"}},
            "response": envelope
            | {
                "data": {
                    "import_id": "example-import",
                    "source_instance_id": "example-library",
                    "revision": 3,
                    "state": "succeeded",
                    "config_revision": 1,
                    "digest": "a" * 64,
                    "expires_at": "2026-11-29T08:00:00Z",
                    "can_import": 1,
                    "conflicts": [],
                    "warnings": [{"external_id": "old-film", "code": "MANUAL_SOURCE_REBIND_REQUIRED", "count": 1}],
                    "mappings": [],
                    "definitions": [
                        {
                            "kind": "subscription",
                            "external_id": "old-film",
                            "manual_source_count": 0,
                            "schedule_report": None,
                            "validation_budget": {},
                            "field_report": {
                                "id": {"status": "converted", "target": "external_id", "value": "old-film"},
                                "media_type": {"status": "converted", "target": "media_type", "value": "movie"},
                                "tmdb_id": {"status": "converted", "target": "tmdb_id", "value": 42},
                                "title": {"status": "converted", "target": "title", "value": "Example Film"},
                                "cloud_account_id": {"status": "converted", "target": "target.binding_id", "value": "example-binding"},
                                "root_id": {"status": "converted", "target": "target.root_id", "value": "100"},
                                "min_file_size_gb": {"status": "converted", "target": "policy.file_filter.min_bytes", "value": 107374183},
                                "manual_sources": {
                                    "status": "requires_review",
                                    "target": "manual_sources",
                                    "counts": {"total": 1, "unchecked": 0, "requires_rebind": 1},
                                },
                                "enable_rapid": {
                                    "status": "not_applicable",
                                    "target": "policy.enable_rapid",
                                    "value": False,
                                    "code": "RAPID_REQUIRES_NATIVE_OPT_IN",
                                },
                            },
                        }
                    ],
                },
            },
        },
    ]


def _stream_and_playback_examples(timestamp: str, trace: dict) -> list[dict]:
    frame = {
        **trace,
        "event_id": 32,
        "event_type": "job.finished",
        "level": "INFO",
        "job_id": "example-job",
        "subscription_id": None,
        "attempt_no": 1,
        "step_key": None,
        "operation_key": None,
        "code": None,
        "created_at": timestamp,
        "payload": {"state": "cancelled"},
    }
    play = {
        "path": "/media/play/{artifact_id}",
        "request": {
            "path_parameters": {"artifact_id": "example-artifact"},
            "query": {"grant": "example-grant-placeholder", "token": "example-token-placeholder"},
            "headers": {"Range": "bytes=0-1023"},
        },
    }
    media_headers = {
        "Cache-Control": "private,no-store",
        "Referrer-Policy": "no-referrer",
        "Accept-Ranges": "bytes",
        "Content-Range": "bytes 0-1023/4096",
        "Content-Length": 1024,
        "Content-Type": "video/mp4",
    }
    return [
        {
            "name": "events-resume-after-last-id",
            "path": "/api/media/events",
            "method": "get",
            "status": 200,
            "content_type": "text/event-stream",
            "request": {"headers": {"Last-Event-ID": 31}, "query": {"job_id": "example-job"}},
            "response": "id: 32\nevent: job.finished\ndata: " + json.dumps(frame, ensure_ascii=False, separators=(",", ":")) + "\n\n",
        },
        {
            **play,
            "name": "playback-byte-range",
            "method": "get",
            "status": 206,
            "content_type": "application/octet-stream",
            "response_headers": media_headers,
            "response": None,
        },
        {
            **play,
            "name": "playback-head-range",
            "method": "head",
            "status": 206,
            "content_type": None,
            "response_headers": media_headers,
            "response": None,
        },
    ]


def default_examples() -> list[dict]:
    timestamp = "2026-11-28T08:00:00Z"
    envelope = {"success": True, "error": None, "timestamp": timestamp, "trace_id": "example-trace"}
    trace = {
        "owner_key": "library:default",
        "actor_key": "admin:example",
        "origin": "admin_api",
        "request_id": "example-request",
        "trace_id": "example-trace",
        "backend_instance_id": "native:example",
    }
    completed_strm_job = _completed_strm_job(timestamp, trace)
    return [
        *_strm_task_examples(envelope, completed_strm_job),
        *_emby_and_notification_examples(envelope),
        *_telegram_command_examples(envelope),
        *_capability_and_default_examples(envelope),
        *_job_examples(envelope, completed_strm_job),
        *_import_examples(envelope),
        *_stream_and_playback_examples(timestamp, trace),
    ]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    schema, examples = export_media_contract(build_contract_app(), default_examples())
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for filename, body in (("openapi", schema), ("examples", examples)):
        output = args.output_dir / f"native-media-backend-v1.{filename}.json"
        output.write_text(json.dumps(body, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
