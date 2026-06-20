from __future__ import annotations

import builtins
import json
from pathlib import Path
from typing import Any

import pytest

from services.dedup.models.scoring import AdultScoringWeights, NormalScoringWeights
from services.dedup.stores.template_store import RuleTemplate, TemplateStore, TemplateStoreError


@pytest.mark.parametrize("name", ["", "   "])
def test_template_store_rejects_blank_template_names(tmp_path: Path, name: str) -> None:
    store = TemplateStore(tmp_path / "templates.json")
    template = RuleTemplate(
        name=name,
        display_name="Blank",
        description="Blank template",
        is_builtin=False,
    )

    with pytest.raises(TemplateStoreError):
        store.create_template(template)

    assert store.get_template(name) is None


@pytest.mark.parametrize("name", [123, None, ["custom"]])
def test_template_store_rejects_non_string_template_names_with_store_error(tmp_path: Path, name: Any) -> None:
    store = TemplateStore(tmp_path / "templates.json")
    template = RuleTemplate(
        name=name,
        display_name="Invalid",
        description="Invalid template",
        is_builtin=False,
    )

    with pytest.raises(TemplateStoreError) as exc_info:
        store.create_template(template)

    assert "Template name must be a string" in str(exc_info.value)


@pytest.mark.parametrize(
    "template",
    [
        RuleTemplate(name="bad_display", display_name=123, description="ok", is_builtin=False),
        RuleTemplate(name="bad_description", display_name="ok", description=["bad"], is_builtin=False),
    ],
)
def test_template_store_rejects_non_string_text_fields(tmp_path: Path, template: RuleTemplate) -> None:
    store = TemplateStore(tmp_path / "templates.json")

    with pytest.raises(TemplateStoreError):
        store.create_template(template)

    assert store.get_template(template.name) is None


def test_template_store_create_rolls_back_memory_state_when_save_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    store = TemplateStore(tmp_path / "templates.json")
    template = RuleTemplate(
        name="custom",
        display_name="Custom",
        description="Custom template",
        is_builtin=False,
    )

    def fail_save() -> None:
        raise OSError("disk full")

    monkeypatch.setattr(store, "_save", fail_save)

    with pytest.raises(OSError):
        store.create_template(template)

    assert store.get_template("custom") is None


def test_template_store_create_detaches_caller_owned_template_instance(tmp_path: Path) -> None:
    store = TemplateStore(tmp_path / "templates.json")
    template = RuleTemplate(
        name="custom",
        display_name="Original",
        description="Original template",
        is_builtin=False,
    )

    created = store.create_template(template)
    template.display_name = "Mutated outside store"
    template.normal_weights.resolution = 99

    persisted = store.get_template("custom")
    assert persisted is not None
    assert persisted.display_name == "Original"
    assert persisted.normal_weights.resolution == NormalScoringWeights().resolution
    assert created is not template


def test_template_store_get_template_returns_copy_for_builtin_template(tmp_path: Path) -> None:
    first = TemplateStore(tmp_path / "first.json")
    second = TemplateStore(tmp_path / "second.json")

    template = first.get_template("default")
    assert template is not None
    template.display_name = "Mutated Builtin"
    template.normal_weights.resolution = 99

    fresh = second.get_template("default")
    assert fresh is not None
    assert fresh.display_name == "默认"
    assert fresh.normal_weights.resolution == NormalScoringWeights().resolution


@pytest.mark.parametrize(
    "template",
    [
        RuleTemplate(
            name="bad_normal_weight",
            display_name="Bad",
            description="Bad template",
            normal_weights=NormalScoringWeights(resolution="30"),
        ),
        RuleTemplate(
            name="bad_adult_weight",
            display_name="Bad",
            description="Bad template",
            adult_weights=AdultScoringWeights(subtitle=True),
        ),
    ],
)
def test_template_store_rejects_non_integer_weight_values(tmp_path: Path, template: RuleTemplate) -> None:
    store = TemplateStore(tmp_path / "templates.json")

    with pytest.raises(TemplateStoreError):
        store.create_template(template)

    assert store.get_template(template.name) is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("display_name", 123),
        ("description", ["bad"]),
    ],
)
def test_template_store_update_rejects_non_string_text_fields(tmp_path: Path, field: str, value: object) -> None:
    store = TemplateStore(tmp_path / "templates.json")
    template = RuleTemplate(
        name="custom",
        display_name="Custom",
        description="Custom template",
        is_builtin=False,
    )
    store.create_template(template)

    setattr(template, field, value)

    with pytest.raises(TemplateStoreError):
        store.update_template(template)


def test_template_store_update_rolls_back_memory_state_when_save_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    store = TemplateStore(tmp_path / "templates.json")
    original = RuleTemplate(
        name="custom",
        display_name="Original",
        description="Original template",
        is_builtin=False,
    )
    store.create_template(original)

    updated = RuleTemplate(
        name="custom",
        display_name="Updated",
        description="Updated template",
        is_builtin=False,
    )

    def fail_save() -> None:
        raise OSError("disk full")

    monkeypatch.setattr(store, "_save", fail_save)

    with pytest.raises(OSError):
        store.update_template(updated)

    persisted = store.get_template("custom")
    assert persisted is not None
    assert persisted.display_name == "Original"
    assert persisted.description == "Original template"


def test_template_store_delete_rolls_back_memory_state_when_save_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    store = TemplateStore(tmp_path / "templates.json")
    template = RuleTemplate(
        name="custom",
        display_name="Custom",
        description="Custom template",
        is_builtin=False,
    )
    store.create_template(template)
    store.set_active_template("custom")

    def fail_save() -> None:
        raise OSError("disk full")

    monkeypatch.setattr(store, "_save", fail_save)

    with pytest.raises(OSError):
        store.delete_template("custom")

    persisted = store.get_template("custom")
    assert persisted is not None
    assert persisted.display_name == "Custom"
    assert store.get_active_template_name() == "custom"


def test_template_store_set_active_rolls_back_memory_state_when_save_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    store = TemplateStore(tmp_path / "templates.json")
    template = RuleTemplate(
        name="custom",
        display_name="Custom",
        description="Custom template",
        is_builtin=False,
    )
    store.create_template(template)

    def fail_save() -> None:
        raise OSError("disk full")

    monkeypatch.setattr(store, "_save", fail_save)

    with pytest.raises(OSError):
        store.set_active_template("custom")

    assert store.get_active_template_name() == "default"
    assert store.get_active_template().name == "default"


def test_template_store_save_oserror_is_wrapped_in_template_store_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    store = TemplateStore(tmp_path / "templates.json")
    template = RuleTemplate(
        name="custom",
        display_name="Custom",
        description="Custom template",
        is_builtin=False,
    )

    def fail_dump(*args: Any, **kwargs: Any) -> None:  # noqa: ARG001
        raise OSError("disk full")

    monkeypatch.setattr("services.dedup.stores.template_store.json.dump", fail_dump)

    with pytest.raises(TemplateStoreError) as exc_info:
        store.create_template(template)

    assert "Template data could not be saved" in str(exc_info.value)
    assert isinstance(exc_info.value.__cause__, OSError)
    assert store.get_template("custom") is None


@pytest.mark.parametrize(
    "template",
    [
        RuleTemplate(
            name="bad_normal_weight",
            display_name="Bad",
            description="Bad template",
            normal_weights=NormalScoringWeights(resolution="30"),
        ),
        RuleTemplate(
            name="bad_adult_weight",
            display_name="Bad",
            description="Bad template",
            adult_weights=AdultScoringWeights(subtitle=True),
        ),
    ],
)
def test_template_store_update_rejects_non_integer_weight_values(tmp_path: Path, template: RuleTemplate) -> None:
    store = TemplateStore(tmp_path / "templates.json")
    original = RuleTemplate(
        name=template.name,
        display_name="Original",
        description="Original template",
        is_builtin=False,
    )
    store.create_template(original)

    with pytest.raises(TemplateStoreError):
        store.update_template(template)

    persisted = store.get_template(template.name)
    assert persisted is not None
    assert persisted.display_name == "Original"
    assert persisted.normal_weights.resolution == NormalScoringWeights().resolution
    assert persisted.adult_weights.subtitle == AdultScoringWeights().subtitle


def test_template_store_load_normalizes_custom_template_identity(tmp_path: Path) -> None:
    storage_path = tmp_path / "templates.json"
    storage_path.write_text(
        json.dumps(
            {
                "custom_templates": {
                    "outer_key": {
                        "name": "inner_name",
                        "display_name": "Drifted",
                        "description": "demo",
                        "is_builtin": True,
                    }
                },
                "active_template": "outer_key",
            }
        ),
        encoding="utf-8",
    )

    store = TemplateStore(storage_path)

    template = store.get_template("outer_key")
    assert template is not None
    assert template.name == "outer_key"
    assert template.is_builtin is False
    assert store.get_template("inner_name") is None
    assert store.get_active_template_name() == "outer_key"
    assert store.get_active_template().name == "outer_key"
    assert {item.name for item in store.get_all_templates()} >= {"outer_key"}


def test_template_store_load_skips_dirty_persisted_template_and_falls_back_active(tmp_path: Path) -> None:
    storage_path = tmp_path / "templates.json"
    storage_path.write_text(
        json.dumps(
            {
                "custom_templates": {
                    "dirty": {
                        "name": "inner_name",
                        "display_name": 123,
                        "description": ["oops"],
                        "normal_weights": {"resolution": "30"},
                        "adult_weights": {"subtitle": True},
                    }
                },
                "active_template": "dirty",
            }
        ),
        encoding="utf-8",
    )

    store = TemplateStore(storage_path)

    assert store.get_template("dirty") is None
    assert store.get_active_template_name() == "default"
    assert store.get_active_template().name == "default"


def test_template_store_load_falls_back_when_persisted_root_is_not_object(tmp_path: Path) -> None:
    storage_path = tmp_path / "templates.json"
    storage_path.write_text(json.dumps([1, 2, 3]), encoding="utf-8")

    store = TemplateStore(storage_path)

    assert store.get_active_template_name() == "default"
    assert store.get_active_template().name == "default"
    assert store.get_template("dirty") is None


def test_template_store_load_falls_back_when_custom_templates_is_not_object(tmp_path: Path) -> None:
    storage_path = tmp_path / "templates.json"
    storage_path.write_text(
        json.dumps({"custom_templates": [], "active_template": "dirty"}),
        encoding="utf-8",
    )

    store = TemplateStore(storage_path)

    assert store.get_active_template_name() == "default"
    assert store.get_active_template().name == "default"
    assert store.get_template("dirty") is None


def test_template_store_load_skips_template_when_normal_weights_is_not_object(tmp_path: Path) -> None:
    storage_path = tmp_path / "templates.json"
    storage_path.write_text(
        json.dumps(
            {
                "custom_templates": {
                    "dirty": {
                        "name": "dirty",
                        "display_name": "Dirty",
                        "description": "Dirty template",
                        "normal_weights": [],
                    }
                },
                "active_template": "dirty",
            }
        ),
        encoding="utf-8",
    )

    store = TemplateStore(storage_path)

    assert store.get_template("dirty") is None
    assert store.get_active_template_name() == "default"
    assert store.get_active_template().name == "default"


def test_template_store_load_skips_template_when_adult_weights_is_not_object(tmp_path: Path) -> None:
    storage_path = tmp_path / "templates.json"
    storage_path.write_text(
        json.dumps(
            {
                "custom_templates": {
                    "dirty": {
                        "name": "dirty",
                        "display_name": "Dirty",
                        "description": "Dirty template",
                        "adult_weights": [],
                    }
                },
                "active_template": "dirty",
            }
        ),
        encoding="utf-8",
    )

    store = TemplateStore(storage_path)

    assert store.get_template("dirty") is None
    assert store.get_active_template_name() == "default"
    assert store.get_active_template().name == "default"


def test_template_store_load_skips_template_when_template_data_is_not_object(tmp_path: Path) -> None:
    storage_path = tmp_path / "templates.json"
    storage_path.write_text(
        json.dumps(
            {
                "custom_templates": {
                    "dirty": [],
                },
                "active_template": "dirty",
            }
        ),
        encoding="utf-8",
    )

    store = TemplateStore(storage_path)

    assert store.get_template("dirty") is None
    assert store.get_active_template_name() == "default"
    assert store.get_active_template().name == "default"


def test_template_store_load_falls_back_when_active_template_is_not_string(tmp_path: Path) -> None:
    storage_path = tmp_path / "templates.json"
    storage_path.write_text(
        json.dumps({"custom_templates": {}, "active_template": []}),
        encoding="utf-8",
    )

    store = TemplateStore(storage_path)

    assert store.get_active_template_name() == "default"
    assert store.get_active_template().name == "default"


def test_template_store_load_skips_persisted_custom_template_with_builtin_name(tmp_path: Path) -> None:
    storage_path = tmp_path / "templates.json"
    storage_path.write_text(
        json.dumps(
            {
                "custom_templates": {
                    "default": {
                        "name": "evil",
                        "display_name": "Shadow Default",
                        "description": "should not load as custom",
                    }
                },
                "active_template": "default",
            }
        ),
        encoding="utf-8",
    )

    store = TemplateStore(storage_path)

    default_template = store.get_template("default")
    assert default_template is not None
    assert default_template.is_builtin is True
    assert default_template.display_name == "默认"
    default_templates = [template for template in store.get_all_templates() if template.name == "default"]
    assert len(default_templates) == 1
    assert all(template.display_name != "Shadow Default" for template in store.get_all_templates())
    assert store.get_active_template_name() == "default"
    assert store.get_active_template().is_builtin is True


def test_template_store_load_oserror_is_wrapped_in_template_store_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    storage_path = tmp_path / "templates.json"
    storage_path.write_text(json.dumps({"custom_templates": {}}), encoding="utf-8")
    real_open = builtins.open

    def fail_open(path: object, *args: Any, **kwargs: Any) -> Any:
        if Path(path) == storage_path:
            raise OSError("permission denied")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", fail_open)

    store = TemplateStore(storage_path)

    with pytest.raises(TemplateStoreError) as exc_info:
        store.get_all_templates()

    assert "Template data could not be loaded" in str(exc_info.value)
    assert isinstance(exc_info.value.__cause__, OSError)
