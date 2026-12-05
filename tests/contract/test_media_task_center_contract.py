import pytest
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel

from domain.media_workflows.models import CommandContext, JobCommand
from tests.contract.test_native_media_api_contract import _resolve
from tests.integration.media_workflows.test_task_center_idempotency import external_tasks, send
from tests.media_workflows_support import media_client as _media_client
from tools.export_media_workflows_contract import build_contract_app, export_media_contract

media_client = _media_client


def models(schema, field):
    if "$ref" in field:
        return [_resolve(schema, field["$ref"])]
    return [model for branch in field.get("anyOf", field.get("oneOf", [])) for model in models(schema, branch)]


def success_data(schema, path, method):
    field = schema["paths"][f"/api/media/task-center{path}"][method]["responses"]["200"]["content"]["application/json"]["schema"]
    (envelope,) = models(schema, field)
    return models(schema, envelope["properties"]["data"])


def test_task_center_export_describes_engine_pages_unavailability_and_action_receipts():
    schema, _ = export_media_contract(build_contract_app(), [])
    summaries = success_data(schema, "", "get")
    assert len(summaries) == 1, "task-center summary needs a named response schema"
    summary = summaries[0]
    assert set(summary["required"]) == {"media", "rapid", "dedup", "warnings", "event_cursor"}
    (warning,) = models(schema, summary["properties"]["warnings"]["items"])
    assert set(warning["required"]) == {"code", "engine"}
    expected_fields = {
        "media": {"job_id", "owner_key", "config_revision", "created_at_ms", "started_at_ms", "queue_position", "effects", "postprocess"},
        "rapid": {"provider", "created_at", "updated_at", "error_code", "progress_bytes", "total_bytes"},
        "dedup": {"created_at", "started_at", "completed_at", "progress", "scanned_count", "total_count"},
    }
    single_pages = success_data(schema, "/{engine}", "get")
    details = success_data(schema, "/{engine}/{task_id}", "get")
    for engine, expected in expected_fields.items():
        pages = models(schema, summary["properties"][engine])
        (available,) = [p for p in pages if p["properties"]["available"].get("const") is True]
        (missing,) = [p for p in pages if p["properties"]["available"].get("const") is False]
        assert available in single_pages and missing in single_pages
        assert set(available["required"]) == {"available", "pagination", "next_cursor", "items", "total"}
        assert available["properties"]["pagination"]["const"] == ("offset" if engine == "dedup" else "cursor")
        assert set(missing["required"]) == {"available", "next_cursor", "items", "total", "warnings"}
        (row,) = models(schema, available["properties"]["items"]["items"])
        assert expected | {"actions", "native_state", "task_id", "version"} <= row["properties"].keys()
        assert row in details
        assert row["properties"]["version"]["type"] == "string" and row["properties"]["engine"]["const"] == engine
        (actions,) = models(schema, row["properties"]["actions"])
        assert {"cancel", "retry"} <= set(actions["required"])
    receipts = success_data(schema, "/{engine}/{task_id}/{action}", "post")
    required = {frozenset(item["required"]) for item in receipts}
    assert frozenset({"engine", "task_id", "cancelled"}) in required
    assert frozenset({"engine", "task_id", "status", "error_code"}) in required
    assert frozenset({"engine", "job_id", "revision", "created", "state", "attempt_no"}) in required
    assert any({"engine", "task_id", "native_state", "version", "actions", "progress_bytes"} <= fields for fields in required)


def validated(response, route):
    assert response.status_code == 200, response.text
    body = response.json()
    parsed, errors = route.response_field.validate(body, {}, loc=("response",))
    assert not errors, errors
    assert isinstance(parsed.data, BaseModel), "response data needs a concrete model"
    assert jsonable_encoder(parsed.data.model_dump(exclude_unset=True)) == body["data"]
    return body["data"]


@pytest.mark.asyncio
async def test_real_engine_responses_match_declared_models_and_keep_absent_fields(media_client, monkeypatch):
    from admin.routes_media_task_center import router

    summary_route, list_route, detail_route, action_route = router.routes
    runtime = media_client.runtime
    ctx = CommandContext("admin:test", "admin_api", "request", "trace", "native:test")
    job = await runtime.jobs.create(JobCommand("library.scan", "root", "fixture", {}, 1, "library:default", ctx))
    task_ids = {"media": job.job_id}
    for engine in ("rapid", "dedup"):
        adapter, _, (first, _) = await external_tasks(engine, "cancel", monkeypatch)
        runtime.task_center.engines[engine] = adapter
        task_ids[engine] = first
    summary = validated(await media_client.get("/api/media/task-center"), summary_route)
    assert summary["warnings"] == []
    for engine, task_id in task_ids.items():
        page = validated(await media_client.get(f"/api/media/task-center/{engine}"), list_route)
        assert "warnings" not in page and page["available"] is True
        row = next(item for item in page["items"] if item["task_id"] == task_id)
        assert row["engine"] == engine and type(row["version"]) is str
        detail = validated(await media_client.get(f"/api/media/task-center/{engine}/{task_id}"), detail_route)
        assert detail["version"] == row["version"]
        if engine == "media":
            assert "queue_position" not in row and "steps" not in row and "attempts" not in row
            queued = validated(await media_client.get("/api/media/task-center/media?view=queue"), list_route)["items"]
            assert next(item["queue_position"] for item in queued if item["task_id"] == task_id) >= 1
        receipt = validated(await send(media_client, engine, task_id, "cancel", row["version"], key=f"{engine}-cancel"), action_route)
        assert receipt["engine"] == engine
        if engine == "media":
            assert receipt["job_id"] == task_id and receipt["state"] == "cancelled"
        elif engine == "rapid":
            assert receipt["task_id"] == task_id and receipt["native_state"] == "cancelled"
            retry = validated(await send(media_client, engine, task_id, "retry", receipt["version"], key="rapid-retry"), action_route)
            assert retry == {"engine": "rapid", "task_id": task_id, "status": "pending", "error_code": None}
        else:
            assert receipt == {"engine": "dedup", "task_id": task_id, "cancelled": True}
    runtime.task_center.engines["rapid"] = None
    missing = validated(await media_client.get("/api/media/task-center/rapid"), list_route)
    assert missing == {"available": False, "items": [], "next_cursor": None, "total": None, "warnings": [{"engine": "rapid", "code": "ENGINE_UNAVAILABLE"}]}
    degraded = validated(await media_client.get("/api/media/task-center"), summary_route)
    assert degraded["rapid"] == missing and degraded["warnings"] == missing["warnings"]
