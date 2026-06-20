from __future__ import annotations

import json

import pytest

from services.dedup.models import DedupConfig
from services.dedup.stores.config_store import ConfigStore, ConfigValidationError


@pytest.mark.asyncio
async def test_config_store_load_rejects_adult_dirs_when_not_list(tmp_path) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps({"adult_dirs": "/AV"}), encoding="utf-8")
    store = ConfigStore(str(config_path))

    config = await store.get_config()

    assert isinstance(config.adult_dirs, list)
    assert config.adult_dirs == ["/AV", "/JAV", "/成人"]


@pytest.mark.asyncio
async def test_config_store_load_preserves_valid_fields_when_scoring_shape_is_dirty(tmp_path) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {
                "clean_mode": "trash",
                "clean_target_dir": "/custom-trash",
                "scoring_config": {"normal_weights": []},
            }
        ),
        encoding="utf-8",
    )
    store = ConfigStore(str(config_path))

    config = await store.get_config()

    assert config.clean_mode == "trash"
    assert config.clean_target_dir == "/custom-trash"
    assert config.scoring_config.normal_weights.resolution == 30


@pytest.mark.asyncio
async def test_config_store_load_preserves_valid_fields_when_adult_scoring_shape_is_dirty(tmp_path) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {
                "clean_mode": "trash",
                "clean_target_dir": "/custom-trash",
                "scoring_config": {"adult_weights": []},
            }
        ),
        encoding="utf-8",
    )
    store = ConfigStore(str(config_path))

    config = await store.get_config()

    assert config.clean_mode == "trash"
    assert config.clean_target_dir == "/custom-trash"
    assert config.scoring_config.adult_weights.subtitle == 25


@pytest.mark.asyncio
async def test_config_store_load_preserves_valid_fields_when_monitor_shape_is_dirty(tmp_path) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {
                "clean_mode": "trash",
                "clean_target_dir": "/custom-trash",
                "monitor_config": [],
            }
        ),
        encoding="utf-8",
    )
    store = ConfigStore(str(config_path))

    config = await store.get_config()

    assert config.clean_mode == "trash"
    assert config.clean_target_dir == "/custom-trash"
    assert config.monitor_config.strategy == "notify"


def test_config_store_validate_config_rejects_non_cid_clean_target_dir_when_clean_mode_move() -> None:
    store = ConfigStore()

    with pytest.raises(ConfigValidationError, match="clean_target_dir 必须是目录 cid"):
        store.validate_config(DedupConfig(clean_mode="move", clean_target_dir="/待清理"))


@pytest.mark.asyncio
async def test_save_config_rolls_back_memory_when_persistence_fails(tmp_path, monkeypatch) -> None:
    config_path = tmp_path / "config.json"
    store = ConfigStore(str(config_path))
    await store.save_config(DedupConfig(clean_mode="trash", clean_target_dir="/old-trash"))
    loaded = await store.get_config()
    assert loaded.clean_mode == "trash"

    async def fail_save(_config: DedupConfig) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(store, "_save_to_file", fail_save)

    with pytest.raises(OSError, match="disk full"):
        await store.save_config(DedupConfig(clean_mode="delete", clean_target_dir="/new-delete"))

    current = await store.get_config()
    assert current.clean_mode == "trash"
    assert current.clean_target_dir == "/old-trash"


@pytest.mark.asyncio
async def test_reset_to_default_rolls_back_memory_when_persistence_fails(tmp_path, monkeypatch) -> None:
    config_path = tmp_path / "config.json"
    store = ConfigStore(str(config_path))
    await store.save_config(DedupConfig(clean_mode="delete", clean_target_dir="/old-delete"))
    loaded = await store.get_config()
    assert loaded.clean_mode == "delete"

    async def fail_save(_config: DedupConfig) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(store, "_save_to_file", fail_save)

    with pytest.raises(OSError, match="disk full"):
        await store.reset_to_default()

    current = await store.get_config()
    assert current.clean_mode == "delete"
    assert current.clean_target_dir == "/old-delete"
