"""核心业务逻辑层

包含评分、检测、解析等核心算法。
仅依赖 models 层。
"""

from .duplicate_detector import (
    DetectionResult,
    DuplicateDetector,
    get_duplicate_detector,
)
from .quality_scorer import (
    QualityScorer,
    _detect_audio_from_path,
    _detect_codec_from_path,
    _detect_hdr_from_path,
    _detect_resolution_from_path,
    _detect_source_from_path,
    get_scorer,
)
from .similarity import (
    SimilarGroup,
    SimilarityMatcher,
    SimilarMatch,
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
