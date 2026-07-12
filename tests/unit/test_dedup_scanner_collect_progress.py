from __future__ import annotations

from services.dedup.services.scanner_sources import _collect_phase_progress


def test_collect_phase_progress_uses_real_ratio_when_total_known() -> None:
    # 采集阶段占 0-45%。已知 Emby TotalRecordCount 时按真实比例推进。
    assert _collect_phase_progress(0, 1000) == 0.0
    assert _collect_phase_progress(500, 1000) == 22.5
    assert _collect_phase_progress(1000, 1000) == 45.0


def test_collect_phase_progress_caps_at_45_even_if_scanned_exceeds_total() -> None:
    # scanned 因跨 MediaSource 展开可能超过 item 总数，进度不得越过采集阶段上限。
    assert _collect_phase_progress(1200, 1000) == 45.0


def test_collect_phase_progress_keeps_moving_without_total() -> None:
    """115 没有上游总数：进度必须随 scanned 持续增长、渐近逼近 45，而不是像
    旧公式 min(45, scanned/100) 那样扫过 4500 文件就永久钉死在 45%。"""
    p_small = _collect_phase_progress(4500, 0)
    p_mid = _collect_phase_progress(26600, 0)
    p_large = _collect_phase_progress(44792, 0)

    # 单调递增，且都严格小于 45（渐近不触顶）
    assert 0.0 < p_small < p_mid < p_large < 45.0
    # 旧 bug 复现点：扫过 4500 不再固定 45
    assert p_small < 45.0
