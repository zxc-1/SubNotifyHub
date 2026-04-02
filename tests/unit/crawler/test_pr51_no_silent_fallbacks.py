from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text("utf-8")


def test_pr51_removed_silent_fallback_patterns() -> None:
    service = _read("crawler/service.py")
    runtime = _read("crawler/runtime.py")
    sehuatang = _read("crawler/plugins/sehuatang.py")
    page_signals = _read("crawler/utils/page_signals.py")

    banned_snippets = [
        (service, 'except Exception:\n                return ""'),
        (service, "except Exception:\n                    cfg = None"),
        (runtime, "except Exception:\n                        delay = 30"),
        (page_signals, "except Exception:\n        return None"),
        (sehuatang, "except Exception:\n                    continue"),
    ]

    offenders: list[str] = []
    for src, snippet in banned_snippets:
        if snippet in src:
            offenders.append(snippet)

    assert not offenders, "发现仍未清理的静默降级/吞没片段:\n" + "\n---\n".join(offenders)
