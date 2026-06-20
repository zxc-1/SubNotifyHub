from core.metrics import Metrics


def test_observe_exports_count_sum_max():
    m = Metrics()
    m.observe("lat_ms", 10.0)
    m.observe("lat_ms", 5.0)
    out = m.export_prometheus()
    assert "lat_ms_count" in out
    assert "lat_ms_sum" in out
    assert "lat_ms_max" in out
    # count should be 2, sum 15, max 10
    assert "lat_ms_count 2.0" in out
    assert "lat_ms_sum 15.0" in out
    assert "lat_ms_max 10.0" in out


def test_set_gauge_ignores_invalid_values_without_poisoning_existing_gauge():
    m = Metrics()
    m.set_gauge("queue_length", 7)

    m.set_gauge("queue_length", "not-a-number")  # type: ignore[arg-type]
    m.set_gauge("queue_length", float("nan"))
    m.set_gauge("queue_length", float("inf"))

    snap = m.snapshot()
    assert snap["gauges"]["queue_length"] == 7.0
    out = m.export_prometheus().lower()
    assert "nan" not in out
    assert "inf" not in out
