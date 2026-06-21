from __future__ import annotations

from pathlib import Path

from services.dedup.stores.template_store import BUILTIN_TEMPLATES, RuleTemplate, TemplateStore


def test_load_non_object_json_falls_back_to_default(tmp_path: Path) -> None:
    """非对象 JSON 模板文件应按格式异常回退默认模板。"""
    storage_path = tmp_path / "templates.json"
    storage_path.write_text("[]", encoding="utf-8")
    store = TemplateStore(storage_path)

    assert store.get_active_template_name() == "default"
    names = {template.name for template in store.get_all_templates()}
    assert "default" in names
    assert set(BUILTIN_TEMPLATES).issubset(names)


def test_template_store_detaches_mutable_template_objects_from_caller_state(tmp_path: Path) -> None:
    storage_path = tmp_path / "templates.json"
    store = TemplateStore(storage_path)
    template = RuleTemplate(name="custom_one", display_name="Original", description="desc")
    original_resolution = template.normal_weights.resolution

    store.create_template(template)

    template.display_name = "Mutated by caller"
    template.normal_weights.resolution = original_resolution + 7

    stored = store.get_template("custom_one")
    assert stored is not None
    assert stored.display_name == "Original"
    assert stored.normal_weights.resolution == original_resolution

    stored.display_name = "Mutated by reader"
    stored.normal_weights.resolution = original_resolution + 9

    fresh = store.get_template("custom_one")
    assert fresh is not None
    assert fresh.display_name == "Original"
    assert fresh.normal_weights.resolution == original_resolution
