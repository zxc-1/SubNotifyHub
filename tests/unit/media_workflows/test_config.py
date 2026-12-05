import json

import pytest
from pydantic import ValidationError


def test_initial_policy_budget_order_and_credentials():
    from services.media_workflows.config import MediaConfig

    config = MediaConfig()
    assert (config.worker_concurrency, config.scan_concurrency, config.account_write_concurrency) == (2, 2, 1)
    assert config.search.sources == []
    assert (config.search.max_hits, config.search.max_candidates, config.search.max_result_bytes) == (2000, 5000, 2097152)
    assert config.search.re0.unlock.enabled is False and config.search.dian115.unlock.max_points_per_run == 0
    assert config.subscription_defaults.enable_rapid is False
    assert config.subscription_defaults.file_filter.extensions is None
    assert config.search.tg_private.session_ref is None
    assert config.jobs.timeout_for("strm.generate") == 10800
    assert config.jobs.timeout_for("strm.task") == 10800
    assert config.jobs.timeout_for("share.strm") == 10800
    assert config.jobs.timeout_for("plan.execute", mode="organize") == 7200
    assert config.jobs.timeout_for("subscription.run", override=37) == 37
    assert not config.postprocess.notify and not config.postprocess.emby_refresh
    assert config.digest() == MediaConfig.model_validate_json(config.model_dump_json()).digest()


@pytest.mark.parametrize(
    "invalid",
    [
        {"unknown": 1},
        {"worker_concurrency": 9},
        {"account_write_concurrency": 2},
        {"lease_seconds": 59, "heartbeat_seconds": 20},
        {"timezone": "Invalid/City"},
        {"cron": "not a cron"},
        {"search": {"re0": {"token": "secret"}}},
        {"search": {"sources": [{"id": "nullbr", "enabled": True}]}},
        {"search": {"sources": [{"id": "re0", "enabled": True}] * 2}},
        {"search": {"tg_private": {"proxy": {"enabled": True}}}},
        {"search": {"pansou": {"base_url": "http://user:password@search.example"}}},
        {"search": {"dian115": {"base_url": "https://search.example/?token=secret"}}},
        {"subscription_defaults": {"file_filter": {"min_bytes": 2, "max_bytes": 1}}},
        {"jobs": {"default_timeout_seconds": 0}},
    ],
)
def test_invalid_or_secret_configuration_is_rejected(invalid):
    from services.media_workflows.config import MediaConfig

    with pytest.raises(ValidationError):
        MediaConfig.model_validate(invalid)


@pytest.mark.parametrize("value", [True, False, 1.0, 2.0])
def test_account_write_concurrency_requires_integer_one(value):
    from services.media_workflows.config import MediaConfig

    with pytest.raises(ValidationError, match="account_write_concurrency"):
        MediaConfig.model_validate({"account_write_concurrency": value})
    with pytest.raises(ValidationError, match="account_write_concurrency"):
        MediaConfig.model_validate_json(json.dumps({"account_write_concurrency": value}))
