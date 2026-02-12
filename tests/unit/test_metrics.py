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
