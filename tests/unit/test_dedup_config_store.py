from __future__ import annotations

import pytest

from services.dedup.models import DedupConfig
from services.dedup.stores.config_store import ConfigStore


@pytest.mark.asyncio
async def test_get_config_returns_an_isolated_snapshot(tmp_path) -> None:
    store = ConfigStore(str(tmp_path / "config.json"))

    config = await store.get_config()
    config.clean_mode = "trash"
    config.adult_dirs.append("/tampered")
    config.scoring_config.normal_weights.resolution = 1

    fresh = await store.get_config()

    assert fresh.clean_mode == "trash"
    assert "/tampered" not in fresh.adult_dirs
    assert fresh.scoring_config.normal_weights.resolution != 1


@pytest.mark.asyncio
async def test_save_config_rolls_back_memory_when_file_write_fails(tmp_path, monkeypatch) -> None:
    store = ConfigStore(str(tmp_path / "config.json"))
    original = await store.get_config()
    updated = original.__class__(clean_mode="trash")

    async def _fail_save(_config):
        raise OSError("disk full")

    monkeypatch.setattr(store, "_save_to_file", _fail_save)

    with pytest.raises(OSError, match="disk full"):
        await store.save_config(updated)

    after = await store.get_config()
    assert after.clean_mode == original.clean_mode


@pytest.mark.asyncio
async def test_memory_only_save_config_is_visible_without_prior_load() -> None:
    store = ConfigStore()
    await store.save_config(DedupConfig(clean_mode="delete"))

    assert (await store.get_config()).clean_mode == "delete"


@pytest.mark.asyncio
async def test_reset_to_default_rolls_back_memory_when_file_write_fails(tmp_path, monkeypatch) -> None:
    store = ConfigStore(str(tmp_path / "config.json"))
    await store.save_config(DedupConfig(clean_mode="delete"))

    async def _fail_save(_config):
        raise OSError("disk full")

    monkeypatch.setattr(store, "_save_to_file", _fail_save)

    with pytest.raises(OSError, match="disk full"):
        await store.reset_to_default()

    assert (await store.get_config()).clean_mode == "delete"
