import json

import pytest
from fastapi import HTTPException
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from rex_bridge.models import RexSubscribePayload, parse_media_id, parse_tmdb_id
from rex_bridge.presenters import read_forward, rex_reply, subscription_item


def test_flat_rex_item_has_native_integer_identity_without_private_fields():
    a = subscription_item(1399, {"name": "Sample", "media_type": "tv", "year": 2011, "uuid": "old"})
    b = subscription_item("1399", {"uuid": "new", "selected_seasons": [2]})
    assert type(a["id"]) is int
    assert a["id"] > 0
    assert a["id"] == b["id"]
    assert a["id"] != subscription_item(1400, {})["id"]
    assert a["tmdbid"] == 1399
    assert a["type"] == "电视剧"
    assert a["year"] == "2011"
    assert not {"uuid", "raw", "selected_seasons", "owner"} & a.keys()
    assert "type" not in b


@pytest.mark.parametrize("value", [True, False, 0, -1, 1.5, "x", "-1", 2**63])
def test_invalid_tmdb_identity_is_rejected(value):
    with pytest.raises(ValueError):
        parse_tmdb_id(value)


def test_tmdb_media_path_is_parsed_without_accepting_other_namespaces():
    assert parse_media_id("tmdb:1399") == 1399
    assert parse_tmdb_id(" 01399 ") == 1399
    for value in ("1399", "imdb:1399", "tmdb:0", "tmdb:-1", "tmdb:1.5", "tmdb:1399/", "tmdb:1399\n"):
        with pytest.raises(ValueError):
            parse_media_id(value)


def test_native_request_maps_type_season_and_source():
    request = RexSubscribePayload(tmdbid="1399", type="电视剧", season="1", media_source="themoviedb", media_id="1399")
    payload = request.to_forward()
    assert (payload.tmdbid, payload.type, payload.season) == ("1399", "tv", 1)
    assert payload.source_tag == "Rex 客户端"


@pytest.mark.parametrize("value, expected", [("电影", "movie"), ("movie", "movie"), (" TV ", "tv"), (None, None)])
def test_native_media_types_are_normalized(value, expected):
    assert RexSubscribePayload(tmdbid=1399, type=value).to_forward().type == expected


@pytest.mark.parametrize(
    "fields",
    [{"media_id": "2"}, {"media_source": "other"}, {"type": "unknown"}, {"year": True}, {"season": -1}],
)
def test_invalid_native_request_is_validation_error(fields):
    with pytest.raises(ValidationError):
        RexSubscribePayload(tmdbid="1399", **fields)


@pytest.mark.parametrize("year", [False, 2011.5, float("inf"), float("nan"), [], {}])
def test_invalid_year_does_not_escape_as_type_error(year):
    with pytest.raises(ValidationError):
        RexSubscribePayload(tmdbid="1399", year=year)


@pytest.mark.parametrize("season", [float("inf"), float("-inf"), float("nan")])
def test_nonfinite_season_is_validation_error(season):
    with pytest.raises(ValidationError):
        RexSubscribePayload(tmdbid="1399", season=season)


@pytest.mark.parametrize(
    "raw",
    [
        {"ok": False, "message": "rejected"},
        JSONResponse({"ok": False, "message": "rejected", "code": "UPSTREAM", "data": {"failure_stage": "forward_bridge"}}, status_code=500),
    ],
)
def test_errors_keep_status_and_become_success_false(raw):
    response = rex_reply(read_forward(raw))
    assert json.loads(response.body)["success"] is False
    assert response.status_code == (raw.status_code if isinstance(raw, JSONResponse) else 200)
    if response.status_code == 500:
        assert json.loads(response.body)["data"]["failure_stage"] == "forward_bridge"


def test_explicit_null_is_not_replaced_by_forward_data():
    response = rex_reply(read_forward({"ok": True, "data": {"subscribed": False}}), data=None)
    assert json.loads(response.body)["data"] is None


@pytest.mark.parametrize("raw", [{"data": []}, {"ok": "true"}, {"ok": 1}, [], JSONResponse({"ok": True}, status_code=500)])
def test_malformed_canonical_response_is_not_success(raw):
    with pytest.raises(HTTPException) as exc:
        read_forward(raw)
    assert exc.value.status_code == 502


def test_error_keeps_trace_code_and_explicit_metadata():
    original = {"ok": False, "msg": "retry", "code": "UPSTREAM", "trace_id": "trace-123", "data": {"failure_stage": "forward_bridge"}}
    converted = rex_reply(read_forward(original), meta={"pending": True})
    assert json.loads(converted.body) == {
        "success": False,
        "message": "retry",
        "code": "UPSTREAM",
        "trace_id": "trace-123",
        "data": {"failure_stage": "forward_bridge"},
        "meta": {"pending": True},
    }


def test_integer_identity_fits_swift_int64_at_upper_boundary():
    largest = (2**63 - 2) // 2
    item = subscription_item(largest, {})
    assert type(item["id"]) is int
    assert 0 < item["id"] <= 2**63 - 1
    with pytest.raises(ValueError):
        subscription_item(largest + 1, {})


def test_response_rebuilds_length_and_keeps_retry_after():
    original = JSONResponse({"ok": False, "message": "retry"}, status_code=503, headers={"Retry-After": "30", "X-Private-Token": "do-not-copy"})
    converted = rex_reply(read_forward(original))
    assert converted.headers["retry-after"] == "30"
    assert int(converted.headers["content-length"]) == len(converted.body)
    assert "x-private-token" not in converted.headers
    assert converted.status_code == 503
