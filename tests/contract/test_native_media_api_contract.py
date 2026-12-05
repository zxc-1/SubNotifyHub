import json
from copy import deepcopy
from urllib.parse import unquote

import pytest


def _refs(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "$ref":
                yield item
            else:
                yield from _refs(item)
    elif isinstance(value, list):
        for item in value:
            yield from _refs(item)


def _resolve(root, ref):
    assert ref.startswith("#/")
    for piece in unquote(ref[2:]).split("/"):
        root = root[piece.replace("~1", "/").replace("~0", "~")]
    return root


def test_native_export_preserves_actual_paths_schemas_and_response_types():
    from tools.export_media_workflows_contract import build_contract_app, default_examples, export_media_contract

    app = build_contract_app()
    original = app.openapi()
    schema, examples = export_media_contract(app, default_examples())
    expected = {path for path in original["paths"] if path.startswith(("/api/media/", "/media/play/"))}
    assert set(schema["paths"]) == expected
    assert "post" in schema["paths"]["/api/media/subscriptions"]
    assert "get" in schema["paths"]["/api/media/capabilities"]
    assert len(schema["components"]["schemas"]) < len(original["components"]["schemas"])
    assert original["paths"]["/api/media/jobs"].keys() == schema["paths"]["/api/media/jobs"].keys()
    for ref in _refs(schema):
        assert _resolve(schema, ref)
    for code in ("401", "403", "404", "409", "422", "429", "502", "503"):
        response = schema["paths"]["/api/media/jobs/{job_id}/cancel"]["post"]["responses"][code]
        model = _resolve(schema, response["content"]["application/json"]["schema"]["$ref"])
        assert set(model["properties"]) == {"success", "data", "error", "timestamp", "trace_id"}

    events = schema["paths"]["/api/media/events"]["get"]
    assert set(events["responses"]["200"]["content"]) == {"text/event-stream"}
    assert events["responses"]["200"]["headers"]["Cache-Control"]["schema"]["type"] == "string"
    assert any(p["name"] == "Last-Event-ID" and p["in"] == "header" for p in events["parameters"])
    assert any(part["content_type"] == "text/event-stream" for part in examples)

    play = schema["paths"]["/media/play/{artifact_id}"]
    assert play["get"]["operationId"] != play["head"]["operationId"]
    assert play["get"]["responses"]["206"]["content"]["application/octet-stream"]["schema"]["format"] == "binary"
    assert play["get"]["responses"]["206"]["headers"]["Content-Range"]
    assert play["get"]["responses"]["302"]["headers"]["Location"]
    assert play["get"]["responses"]["416"]
    assert "content" not in play["head"]["responses"]["206"]
    assert "content" not in play["get"]["responses"]["403"]
    assert {(param["in"], param["name"]) for param in play["get"]["parameters"]} >= {
        ("query", "grant"),
        ("query", "token"),
        ("header", "Range"),
    }


def test_telegram_command_contract_publishes_definition_and_review_examples():
    from tools.export_media_workflows_contract import build_contract_app, default_examples, export_media_contract

    schema, examples = export_media_contract(build_contract_app(), default_examples())
    create = next(row for row in examples if row["name"] == "telegram-command-definition")
    review = next(row for row in examples if row["name"] == "telegram-command-review")
    assert create["request"]["body"]["retry_count"] == 0
    assert review["request"]["body"]["resolution"] == "reply_received"
    for sample in (create, review):
        assert schema["paths"][sample["path"]]["post"]["security"] == [{"AdminSession": []}]
    assert {"response_received", "sent_message_id", "resolution"} <= set(schema["components"]["schemas"]["CommandHistoryItem"]["properties"])


def test_subscription_form_can_read_defaults_and_search_warnings_from_openapi():
    from tools.export_media_workflows_contract import build_contract_app, default_examples, export_media_contract

    schema, examples = export_media_contract(build_contract_app(), default_examples())
    response = schema["paths"]["/api/media/subscription-defaults"]["get"]["responses"]["200"]
    envelope = _resolve(schema, response["content"]["application/json"]["schema"]["$ref"])
    data = envelope["properties"]["data"]["anyOf"]
    assert any("$ref" in option for option in data), "subscription defaults must describe the form fields"
    defaults = _resolve(schema, next(option["$ref"] for option in data if "$ref" in option))
    assert set(defaults["required"]) == {"revision", "target", "policy", "schedule", "cleanup", "organization"}
    target_types = defaults["properties"]["target"]["anyOf"]
    assert {"type": "null"} in target_types
    target = _resolve(schema, next(option["$ref"] for option in target_types if "$ref" in option))
    assert set(target["required"]) == {"binding_id", "root_id"}
    policy = _resolve(schema, defaults["properties"]["policy"]["$ref"])
    assert {"search_keywords", "search_sources", "enable_rapid"} <= set(policy["properties"])
    assert {"type": "null"} in policy["properties"]["organize"]["anyOf"]
    cleanup = _resolve(schema, defaults["properties"]["cleanup"]["$ref"])
    assert {"upgrade_accounts", "accounts", "archive_strm", "inactive_days"} <= set(cleanup["properties"])
    organization = _resolve(schema, defaults["properties"]["organization"]["$ref"])
    assert {"rules", "templates", "season_directory_format", "year_strategy"} <= set(organization["properties"])
    schedule = _resolve(schema, defaults["properties"]["schedule"]["$ref"])
    assert {"enabled", "cron", "timezone"} <= set(schedule["properties"])
    warning = schema["components"]["schemas"]["ConfigView"]["properties"]["warnings"]["items"]
    assert set(_resolve(schema, warning["$ref"])["required"]) == {"source", "code"}
    sample = next(row for row in examples if row["path"] == "/api/media/subscription-defaults")
    assert sample["response"]["data"]["policy"]["search_sources"] == ["tg_public", "pansou"]
    assert sample["response"]["data"]["cleanup"]["upgrade_accounts"] == {"example-115": True}


def test_catalog_subscription_sources_and_batches_publish_their_response_fields():
    from tools.export_media_workflows_contract import build_contract_app, export_media_contract

    schema, _ = export_media_contract(build_contract_app(), [])

    def data_for(path, method):
        response = schema["paths"]["/api/media/" + path][method]["responses"]["200"]
        envelope = _resolve(schema, response["content"]["application/json"]["schema"]["$ref"])
        shapes = [_resolve(schema, option["$ref"]) for option in envelope["properties"]["data"]["anyOf"] if "$ref" in option]
        assert shapes, (path, method)
        return shapes

    sources = "subscriptions/{subscription_id}/sources"
    listing = data_for(sources, "get")[0]
    source = _resolve(schema, listing["properties"]["items"]["items"]["$ref"])
    assert {"source_id", "resource_kind", "masked_ref", "validation_state", "checked_at", "next_check_at"} <= set(source["required"])
    assert {"secret_ref", "url", "password"}.isdisjoint(source["properties"])
    for path, method in ((sources, "post"), (sources + "/{source_id}", "patch"), (sources + "/{source_id}", "delete")):
        assert set(data_for(path, method)[0]["required"]) == {"revision", "source"}
    batch = data_for("subscriptions/batch-runs/{batch_id}/items", "get")[0]
    leaf = _resolve(schema, batch["properties"]["items"]["items"]["$ref"])
    assert {"subscription_id", "observed_revision", "status", "child_job_id", "reason"} <= set(leaf["properties"])
    assert data_for("subscriptions/batch-{action}", "post")[0]["properties"]["items"]["type"] == "array"
    items = data_for("subscriptions/{subscription_id}/items", "get")[0]
    entry = _resolve(schema, items["properties"]["items"]["items"]["$ref"])
    assert {"season", "episode", "acquisition_state", "artifact_state", "verified_at"} <= set(entry["required"])
    catalog = data_for("catalog/search", "get")[0]
    title = _resolve(schema, catalog["properties"]["items"]["items"]["$ref"])
    assert {"id", "media_type"} <= set(title["required"])
    details = data_for("catalog/{media_type}/{tmdb_id}", "get")
    assert any("episodes" in item["properties"] for item in details)
    assert title in details


def test_import_preview_publishes_the_per_field_report_and_a_validated_example():
    from tools.export_media_workflows_contract import build_contract_app, default_examples, export_media_contract

    schema, examples = export_media_contract(build_contract_app(), default_examples())
    response = schema["paths"]["/api/media/imports/{import_id}"]["get"]["responses"]["200"]
    envelope = _resolve(schema, response["content"]["application/json"]["schema"]["$ref"])
    data = envelope["properties"]["data"]["anyOf"]
    assert any("$ref" in option for option in data), "the import preview data must describe its definitions"
    preview = _resolve(schema, next(option["$ref"] for option in data if "$ref" in option))
    definition = _resolve(schema, preview["properties"]["definitions"]["items"]["$ref"])
    assert "field_report" in definition["required"]
    field = _resolve(schema, definition["properties"]["field_report"]["additionalProperties"]["$ref"])
    assert set(field["properties"]["status"]["enum"]) == {"converted", "requires_review", "not_applicable"}
    assert {"status", "target"} <= set(field["required"])
    assert any(example["name"] == "legacy-import-field-report" for example in examples)


def test_job_contract_exposes_typed_postprocess_receipts_and_example():
    from tools.export_media_workflows_contract import build_contract_app, default_examples, export_media_contract

    schema, examples = export_media_contract(build_contract_app(), default_examples())
    job = schema["components"]["schemas"]["JobView"]
    assert "effects" in job["required"]
    assert "cancel_requested_at" in job["required"]
    assert {option.get("type") for option in job["properties"]["cancel_requested_at"]["anyOf"]} == {"string", "null"}
    effects = _resolve(schema, job["properties"]["effects"]["$ref"])
    assert set(effects["required"]) == {"verified_files", "committed_artifacts", "unknown_operations"}
    assert all(field["type"] == "integer" and field["minimum"] == 0 for field in effects["properties"].values())
    assert "postprocess" in job["required"]
    postprocess = _resolve(schema, job["properties"]["postprocess"]["$ref"])
    assert set(postprocess["required"]) == {"notify", "emby_refresh"}
    for field in postprocess["properties"].values():
        receipt = _resolve(schema, field["items"]["$ref"])
        assert set(receipt["required"]) == {"event_id", "revision", "state", "counts", "actions"}
    sample = next(row for row in examples if row["name"] == "job-postprocess-receipts")["response"]["data"]
    assert sample["effects"] == {"verified_files": 1, "committed_artifacts": 1, "unknown_operations": 0}
    assert sample["state"] == "succeeded" and sample["postprocess"]["notify"][0]["state"] == "unknown"


def test_health_contract_types_the_worker_with_its_execution_capacity():
    from tools.export_media_workflows_contract import build_contract_app, default_examples, export_media_contract

    schema, _ = export_media_contract(build_contract_app(), default_examples())
    worker = _resolve(schema, schema["components"]["schemas"]["HealthView"]["properties"]["worker"]["$ref"])
    assert set(worker["required"]) == {"active", "capacity", "last_tick_at"}
    assert (worker["properties"]["capacity"]["type"], worker["properties"]["capacity"]["minimum"]) == ("integer", 1)


def test_strm_task_contract_publishes_all_success_schemas_and_history_pagination():
    from tools.export_media_workflows_contract import build_contract_app, default_examples, export_media_contract

    schema, examples = export_media_contract(build_contract_app(), default_examples())
    root = "/api/media/strm-tasks"
    single = root + "/{task_id}"
    history = single + "/history"
    for path, method, status, shape in (
        (root, "get", "200", "Page[StrmTaskView]"),
        (root, "post", "201", "StrmTaskView"),
        (single, "get", "200", "StrmTaskView"),
        (single, "patch", "200", "StrmTaskView"),
        (single, "delete", "200", "StrmTaskView"),
        (single + "/runs", "post", "202", "ReceiptView"),
        (history, "get", "200", "Page[JobView]"),
    ):
        response = schema["paths"][path][method]["responses"][status]
        envelope = _resolve(schema, response["content"]["application/json"]["schema"]["$ref"])
        model = _resolve(schema, next(option["$ref"] for option in envelope["properties"]["data"]["anyOf"] if "$ref" in option))
        assert model["title"] == shape

    history_params = {param["name"]: param["schema"] for param in schema["paths"][history]["get"]["parameters"] if param["in"] == "query"}
    assert history_params["limit"] == {"type": "integer", "maximum": 200, "minimum": 1, "default": 50, "title": "Limit"}
    assert {"type": "string"} in history_params["cursor"]["anyOf"]
    definition = next(row for row in examples if row["name"] == "strm-task-definition")
    runs = next(row for row in examples if row["name"] == "strm-task-history")
    assert definition["response"]["data"]["path_mappings"][0]["mapping_id"] == "movies"
    run = runs["response"]["data"]["items"][0]
    assert run["subject_ref"] == definition["response"]["data"]["task_id"]
    assert run["kind"] == "strm.task" and run["state"] == "succeeded"


def test_notification_status_contract_publishes_distinct_telegram_states():
    from tools.export_media_workflows_contract import build_contract_app, default_examples, export_media_contract

    schema, examples = export_media_contract(build_contract_app(), default_examples())
    status = schema["components"]["schemas"]["TelegramNotificationStatus"]
    assert set(status["properties"]["state"]["enum"]) == {"disabled", "dry_run", "unconfigured", "ready"}
    sample = next(row for row in examples if row["name"] == "notification-status")
    assert sample["response"]["data"]["telegram"] == {"enabled": True, "configured": False, "state": "unconfigured"}


@pytest.mark.parametrize(
    "suffix,status,name,fields",
    [
        ("sync-items", "200", "emby-sync-items", {"server_id", "scanned", "observed"}),
        ("deletions/{job_id}/reconcile", "202", "emby-reconcile-deletion", {"job_id", "state", "revision", "attempt_no", "created"}),
    ],
)
def test_emby_sync_and_deletion_reconciliation_publish_typed_receipts(suffix, status, name, fields):
    from tools.export_media_workflows_contract import build_contract_app, default_examples, export_media_contract

    schema, examples = export_media_contract(build_contract_app(), default_examples())
    path = "/api/media/emby/server/" + suffix
    response = schema["paths"][path]["post"]["responses"][status]
    envelope = _resolve(schema, response["content"]["application/json"]["schema"]["$ref"])
    model = _resolve(schema, next(option["$ref"] for option in envelope["properties"]["data"]["anyOf"] if "$ref" in option))
    assert set(model["required"]) == fields
    if suffix == "sync-items":
        for field in ("scanned", "observed"):
            assert model["properties"][field]["minimum"] == 0
    else:
        assert model["properties"]["state"]["const"] == "reconciling"
        assert model["properties"]["created"]["const"] is False

    sample = next(row for row in examples if row["name"] == name)
    assert sample["path"] == path
    assert set(sample["response"]["data"]) == fields


def test_exporter_rejects_invalid_example_values_using_route_models():
    from tools.export_media_workflows_contract import build_contract_app, default_examples, export_media_contract

    app = build_contract_app()
    examples = default_examples()
    invalid_revision = deepcopy(next(row for row in examples if row["name"] == "accepted-job-cancellation"))
    invalid_revision["request"]["body"]["expected_revision"] = 0
    with pytest.raises(ValueError, match="request body"):
        export_media_contract(app, [invalid_revision])

    invalid_response = deepcopy(next(row for row in examples if row["name"] == "accepted-job-cancellation"))
    invalid_response["response"]["data"].pop("job_id")
    with pytest.raises(ValueError, match="response body"):
        export_media_contract(app, [invalid_response])

    invalid_event = deepcopy(next(row for row in examples if row["content_type"] == "text/event-stream"))
    invalid_event["response"] = invalid_event["response"].replace('"level":"INFO"', '"level":"unknown"')
    with pytest.raises(ValueError, match="event payload"):
        export_media_contract(app, [invalid_event])


def test_export_cli_artifacts_are_deterministic_and_referenced(tmp_path):
    from tools.export_media_workflows_contract import main

    main(["--output-dir", str(tmp_path)])
    schema_path = tmp_path / "native-media-backend-v1.openapi.json"
    examples_path = tmp_path / "native-media-backend-v1.examples.json"
    initial = schema_path.read_bytes(), examples_path.read_bytes()
    main(["--output-dir", str(tmp_path)])
    assert initial == (schema_path.read_bytes(), examples_path.read_bytes())
    schema, examples = (json.loads(part) for part in initial)
    assert examples
    for example in examples:
        assert str(example["status"]) in schema["paths"][example["path"]][example["method"]]["responses"]
