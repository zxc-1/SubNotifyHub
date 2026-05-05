# -*- coding: utf-8 -*-
"""Templates module response schemas: list / detail / create / delete / set-active."""

from __future__ import annotations

from typing import List, Optional

from ._envelope import DedupSuccessEnvelope, _StrictData
from .config import AdultScoringWeightsItem, NormalScoringWeightsItem


class TemplateListItem(_StrictData):
    """``GET /templates`` 列表元素。"""

    name: str
    display_name: str
    description: str
    is_builtin: bool
    is_active: bool


class TemplatesListData(_StrictData):
    """``GET /templates`` 的 ``data`` 子结构。"""

    templates: List[TemplateListItem]
    active_template: Optional[str] = None
    total_count: int


class TemplateDetailData(_StrictData):
    """``GET /templates/{name}`` 的 ``data`` 子结构。"""

    name: str
    display_name: str
    description: str
    is_builtin: bool
    normal_weights: NormalScoringWeightsItem
    adult_weights: AdultScoringWeightsItem


class TemplateCreatedData(_StrictData):
    """``POST /templates`` 的 ``data`` 子结构。"""

    name: str
    display_name: str
    message: str


class TemplateDeletedData(_StrictData):
    """``DELETE /templates/{name}`` 的 ``data`` 子结构。"""

    name: str
    deleted: bool
    message: str


class TemplateActivatedData(_StrictData):
    """``PUT /templates/active`` 的 ``data`` 子结构。"""

    name: str
    display_name: str
    message: str


GetTemplatesResponse = DedupSuccessEnvelope[TemplatesListData]
GetTemplateDetailResponse = DedupSuccessEnvelope[TemplateDetailData]
CreateTemplateResponse = DedupSuccessEnvelope[TemplateCreatedData]
DeleteTemplateResponse = DedupSuccessEnvelope[TemplateDeletedData]
SetActiveTemplateResponse = DedupSuccessEnvelope[TemplateActivatedData]


__all__ = [
    "TemplateListItem",
    "TemplatesListData",
    "TemplateDetailData",
    "TemplateCreatedData",
    "TemplateDeletedData",
    "TemplateActivatedData",
    "GetTemplatesResponse",
    "GetTemplateDetailResponse",
    "CreateTemplateResponse",
    "DeleteTemplateResponse",
    "SetActiveTemplateResponse",
]
