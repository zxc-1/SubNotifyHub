from __future__ import annotations

from pathlib import Path


def test_telegram_notifier_moves_fallback_caller_and_send_pipeline_out_of_main_file() -> None:
    source = Path("notifier/telegram/telegram_notifier.py").read_text(encoding="utf-8")

    assert "class _LocalTelegramCaller" not in source
    assert "def _build_caption_entities(" not in source
    assert "def _build_image_candidates(" not in source
    assert "async def _send_chunks(" not in source
    assert "async def _prepare_remote_candidate(" not in source
    assert "async def _try_send_candidate(" not in source
    assert "async def _send_photo_candidates(" not in source
