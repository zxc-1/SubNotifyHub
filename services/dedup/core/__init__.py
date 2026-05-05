"""核心业务逻辑层

包含评分、检测、解析等核心算法。
仅依赖 models 层。
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING
from typing import Any as _Any

if TYPE_CHECKING:
    QualityScorer: _Any
    get_scorer: _Any
    DuplicateDetector: _Any
    DetectionResult: _Any
    get_duplicate_detector: _Any
    SimilarityMatcher: _Any
    SimilarMatch: _Any
    SimilarGroup: _Any
    get_similarity_matcher: _Any
    _detect_resolution_from_path: _Any
    _detect_codec_from_path: _Any
    _detect_source_from_path: _Any
    _detect_hdr_from_path: _Any
    _detect_audio_from_path: _Any

__all__ = [
    "QualityScorer",
    "get_scorer",
    "DuplicateDetector",
    "DetectionResult",
    "get_duplicate_detector",
    "SimilarityMatcher",
    "SimilarMatch",
    "SimilarGroup",
    "get_similarity_matcher",
    "_detect_resolution_from_path",
    "_detect_codec_from_path",
    "_detect_source_from_path",
    "_detect_hdr_from_path",
    "_detect_audio_from_path",
]

_EXPORT_MAP = {
    "QualityScorer": ".quality_scorer",
    "get_scorer": ".quality_scorer",
    "DuplicateDetector": ".duplicate_detector",
    "DetectionResult": ".duplicate_detector",
    "get_duplicate_detector": ".duplicate_detector",
    "SimilarityMatcher": ".similarity",
    "SimilarMatch": ".similarity",
    "SimilarGroup": ".similarity",
    "get_similarity_matcher": ".similarity",
    "_detect_resolution_from_path": ".quality_scorer",
    "_detect_codec_from_path": ".quality_scorer",
    "_detect_source_from_path": ".quality_scorer",
    "_detect_hdr_from_path": ".quality_scorer",
    "_detect_audio_from_path": ".quality_scorer",
}


def _module_for(name: str):
    return import_module(_EXPORT_MAP[name], __name__)


def __getattr__(name: str):
    if name in __all__:
        return getattr(_module_for(name), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
