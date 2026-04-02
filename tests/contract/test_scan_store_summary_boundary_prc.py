import inspect
from pathlib import Path

from services.dedup.stores import scan_store as scan_store_module

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCAN_STORE_PATH = PROJECT_ROOT / "services" / "dedup" / "stores" / "scan_store.py"


def test_scan_store_keeps_explicit_summary_query_columns_contract() -> None:
    assert scan_store_module.SUMMARY_QUERY_COLUMNS == ("duplicate_groups", "reclaimable_size")


def test_scan_store_source_does_not_use_json_extract_summary_json() -> None:
    source = SCAN_STORE_PATH.read_text(encoding="utf-8")
    assert "json_extract(summary_json" not in source


def test_scan_store_query_methods_filter_by_explicit_columns_only() -> None:
    get_stats_src = inspect.getsource(scan_store_module.ScanStore.get_stats)
    cleanable_src = inspect.getsource(scan_store_module.ScanStore.get_cleanable_results)

    assert "SUM(reclaimable_size)" in get_stats_src
    assert "duplicate_groups >= ?" in cleanable_src
    assert "reclaimable_size >= ?" in cleanable_src
    assert "summary_json" not in get_stats_src
    assert "summary_json" not in cleanable_src
