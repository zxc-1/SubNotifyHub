"""Native routes name resources, and every DELETE carries the revision it removes in the query string."""

import re

import pytest

from tools.export_media_workflows_contract import build_contract_app, export_media_contract

# Procedure-style segments such as create-task or list-tasks; resources use nouns and HTTP methods.
CRUD_VERB = re.compile(r"^(create|list|get|update|delete|parse|test)-")
# The task center shares one enumerated action segment across engines (API spec section 3).
SHARED_ACTION = "/api/media/task-center/{engine}/{task_id}/{action}"
MODULE_QUALIFIED = re.compile(r"^[a-z][a-z0-9_]*__")
DUPLICATE_SUFFIX = re.compile(r"___\d+$")

# Deletes without an object revision, and why a stale client cannot overwrite anyone's change.
UNVERSIONED = {
    "/api/media/share-playback/grants/{source_id}": "revocation is one-way and idempotent; reissue creates new grants",
    "/api/media/rename-tools/history": "clears an append-only log as a whole",
}


@pytest.fixture(scope="module")
def schema():
    exported, _ = export_media_contract(build_contract_app(), [])
    return exported


def test_native_paths_name_resources_instead_of_procedures(schema):
    for path in schema["paths"]:
        segments = path.strip("/").split("/")
        assert not any(CRUD_VERB.match(segment) for segment in segments), path
        assert not re.search(r"/(cancel|task)/\{", path), path
        assert path == SHARED_ACTION or "{action}" not in segments, path


def test_exported_schema_names_are_not_module_qualified(schema):
    # FastAPI falls back to module__path__Name (and ApiResponse_Name___1) when two models share a
    # name; generated frontend types would then change whenever a file moves.
    names = schema["components"]["schemas"]
    assert [name for name in names if MODULE_QUALIFIED.match(name) or DUPLICATE_SUFFIX.search(name)] == []


def test_native_deletes_take_expected_revision_as_a_required_query_parameter(schema):
    deletes = {path: item["delete"] for path, item in schema["paths"].items() if "delete" in item}
    assert set(UNVERSIONED) <= set(deletes)
    for path, operation in sorted(deletes.items()):
        assert "requestBody" not in operation, path
        query = {parameter["name"]: parameter for parameter in operation.get("parameters", []) if parameter["in"] == "query"}
        if path in UNVERSIONED:
            assert "expected_revision" not in query, path
            continue
        revision = query.get("expected_revision")
        assert revision is not None and revision["required"] is True, path
        assert revision["schema"]["type"] == "integer" and revision["schema"]["exclusiveMinimum"] == 0, path
