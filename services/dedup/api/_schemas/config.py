# -*- coding: utf-8 -*-
"""Config module response schemas: status / get / update."""

from __future__ import annotations

from typing import List

from ._envelope import DedupSuccessEnvelope, _StrictData


class IntegrationItem(_StrictData):
    """``/config/status`` 中 cloud115 / emby 子项。"""

    configured: bool
    connected: bool
    message: str


class ConfigStatusData(_StrictData):
    """``GET /config/status`` 的 ``data`` 子结构。"""

    cloud115: IntegrationItem
    emby: IntegrationItem


class NormalScoringWeightsItem(_StrictData):
    resolution: int
    codec: int
    source: int
    hdr: int
    audio: int
    release_group: int


class AdultScoringWeightsItem(_StrictData):
    subtitle: int
    mosaic: int
    resolution: int
    source: int
    studio: int
    special_tags: int


class ScoringConfigItem(_StrictData):
    normal_weights: NormalScoringWeightsItem
    adult_weights: AdultScoringWeightsItem


class DedupConfigData(_StrictData):
    """``GET /config`` 的 ``data`` 子结构。"""

    adult_dirs: List[str]
    clean_mode: str
    clean_target_dir: str
    scoring_config: ScoringConfigItem


class DedupConfigUpdatedData(_StrictData):
    """``PUT /config`` 的 ``data`` 子结构 (handler 仅返回 message)。"""

    message: str


GetConfigStatusResponse = DedupSuccessEnvelope[ConfigStatusData]
GetDedupConfigResponse = DedupSuccessEnvelope[DedupConfigData]
UpdateDedupConfigResponse = DedupSuccessEnvelope[DedupConfigUpdatedData]


__all__ = [
    "IntegrationItem",
    "ConfigStatusData",
    "NormalScoringWeightsItem",
    "AdultScoringWeightsItem",
    "ScoringConfigItem",
    "DedupConfigData",
    "DedupConfigUpdatedData",
    "GetConfigStatusResponse",
    "GetDedupConfigResponse",
    "UpdateDedupConfigResponse",
]
