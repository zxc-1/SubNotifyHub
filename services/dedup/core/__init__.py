"""核心业务逻辑层

包含评分、检测、解析等核心算法。
仅依赖 models 层。
"""

from .quality_scorer import (
    QualityScorer,
    get_scorer,
    _detect_resolution_from_path,
    _detect_codec_from_path,
    _detect_source_from_path,
    _detect_hdr_from_path,
    _detect_audio_from_path,
)
from .duplicate_detector import (
    DuplicateDetector,
    DetectionResult,
    get_duplicate_detector,
)
from .similarity import (
    SimilarityMatcher,
    SimilarMatch,
    SimilarGroup,
    get_similarity_matcher,
)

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
