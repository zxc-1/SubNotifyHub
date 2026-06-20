from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, TypedDict

from core.stage_timer import StageTimer


class ShareResolverDecisionPayload(TypedDict):
    decision_name: str
    auto_pick: bool
    used_match_context: dict[str, Any]


@dataclass(slots=True)
class ResolveShareCommand:
    chat_id: int
    user_id: int
    share_url: str
    hint_text: str | None = None
    hint_text_raw: str | None = None
    season_hint: int | None = None
    explicit_tmdb_id: int | None = None


@dataclass(slots=True)
class ResolveShareState:
    share_code: str = ""
    receive_code: str = ""
    share_code_hash: str = ""
    cached_strong: dict[str, Any] | None = None
    cached_weak: dict[str, Any] | None = None
    file_sig: str | None = None
    best: dict[str, Any] = field(default_factory=dict)
    decision_trace: list[str] = field(default_factory=list)
    timer: StageTimer = field(default_factory=StageTimer)
    trace_id: str = ""
    rc_from_url: bool = False
    rc_from_cache: bool = False
    sig_mismatch: bool = False
    evidence_temp_unavailable: bool = False
    evidence_weak: bool = False
    evidence_reason: str | None = None
    evidence_reason_code: str | None = None
    evidence_error: dict[str, Any] | None = None
    hints_main: list[str] = field(default_factory=list)
    hints_msg: list[str] = field(default_factory=list)
    hints_extra: list[str] = field(default_factory=list)
    hints2: list[str] = field(default_factory=list)
    q_title: str = ""
    q_year: int | None = None
    tvish: bool = False
    season_hint_eff: int | None = None
    force_mt: str | None = None
    clean_title: str = ""
    clean_year: int | None = None
    clean_conf: float = 0.0
    clean_media_hint: str | None = None
    standard_rate: float = 0.0
    episode_set: list[Any] = field(default_factory=list)
    episode_best_files: list[Any] = field(default_factory=list)
    episode_dup_count: int = 0
    count_mismatch: bool = False
    share_title: str = ""
    filename: str = ""
    hint_name: str = ""
    dir_path: list[Any] = field(default_factory=list)
    video_samples: list[Any] = field(default_factory=list)
    video_count: int = 0
    vc_reliable: bool = False
    evidence_level: int = 2
    evidence_level_desc: str = ""
    cached_fp_tid: Any = None
    cands_all: list[dict[str, Any]] = field(default_factory=list)
    cands_show: list[dict[str, Any]] = field(default_factory=list)
    used_season: int | None = None
    used_title: str = ""
    used_year: int | None = None
    used_mt: str = ""
    selected_hints: list[Any] = field(default_factory=list)
    has_main_hint: bool = False


@dataclass(slots=True)
class HintPackState:
    hints_main: list[str] = field(default_factory=list)
    hints_msg: list[str] = field(default_factory=list)
    hints_extra: list[str] = field(default_factory=list)
    hints2: list[str] = field(default_factory=list)
    q_title: str = ""
    q_year: int | None = None
    tvish: bool = False
    season_hint_eff: int | None = None
    force_mt: str | None = None
    clean_title: str = ""
    clean_year: int | None = None
    clean_conf: float = 0.0
    clean_media_hint: str | None = None
    standard_rate: float = 0.0
    episode_set: list[Any] = field(default_factory=list)
    episode_best_files: list[Any] = field(default_factory=list)
    episode_dup_count: int = 0
    count_mismatch: bool = False
    share_title: str = ""
    filename: str = ""
    hint_name: str = ""
    dir_path: list[Any] = field(default_factory=list)
    video_samples: list[Any] = field(default_factory=list)
    video_count: int = 0
    vc_reliable: bool = False
    evidence_temp_unavailable: bool = False
    evidence_weak: bool = False
    evidence_level: int = 2
    evidence_level_desc: str = ""
    selected_hints: list[Any] = field(default_factory=list)
    has_main_hint: bool = False


@dataclass(slots=True)
class ShareEvidenceState:
    ok: bool = False
    best: dict[str, Any] = field(default_factory=dict)
    share_title: str = ""
    filename: str = ""
    hint_name: str = ""
    dir_path: list[Any] = field(default_factory=list)
    video_samples: list[Any] = field(default_factory=list)
    video_file_names: list[Any] = field(default_factory=list)
    video_files: list[Any] = field(default_factory=list)
    video_count: int = 0
    vc_reliable: bool = False
    file_sig: str = ""
    temp_unavailable: bool = False
    evidence_weak: bool = False
    fallback: bool = False
    reason: str = ""
    reason_code: str = ""
    error: Any = None


@dataclass(slots=True)
class FinalizeBranchState:
    kind: str = ""
    out: dict[str, Any] = field(default_factory=dict)
    note: str = ""
    from_source: str = ""
    used_title: str = ""
    used_year: int | None = None
    used_mt: str = ""
    used_season: int | None = None
    cands_all: list[dict[str, Any]] = field(default_factory=list)
    cands_show: list[dict[str, Any]] = field(default_factory=list)
    picked: dict[str, Any] | None = None
    ok_pick: bool = False
    auto_strength: str = ""
    decision: str = ""
    decision_code: str = ""
    finish_tmdb_id: int | None = None
    finish_media_type: str = ""
    tmdb_id: int | None = None
    media_type: str = ""


def _safe_int_or_none(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _payload_list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, (list, tuple)) else []


@dataclass(slots=True)
class CandidateBuildContext:
    q_title: str = ""
    q_year: int | None = None
    used_title: str = ""
    used_year: int | None = None
    used_mt: str = ""
    used_season: int | None = None
    force_mt: str | None = None
    selected_hints: list[Any] = field(default_factory=list)
    has_main_hint: bool = False
    cached_strong: dict[str, Any] | None = None
    cached_weak: dict[str, Any] | None = None
    evidence_level: int = 2
    evidence_level_desc: str = ""
    count_mismatch: bool = False


@dataclass(slots=True)
class TmdbCandidatePackState:
    cands_all: list[dict[str, Any]] = field(default_factory=list)
    cands_show: list[dict[str, Any]] = field(default_factory=list)
    used_season: int | None = None
    used_title: str = ""
    used_year: int | None = None
    used_mt: str = ""
    selected_hints: list[Any] = field(default_factory=list)
    hint_src: dict[str, str] = field(default_factory=dict)
    has_main_hint: bool = False
    skip_stage_b_reason: str = ""
    locked: bool = False
    locked_tmdb_id: int | None = None
    lock_reason: str = ""
    lock_external_id: str = ""
    lock_provider: str = ""
    lock_stage: str = ""
    decision_name: str = ""
    auto_pick: bool = False
    used_match_context: dict[str, Any] = field(default_factory=dict)


def _normalize_used_match_context(
    value: Any,
    *,
    used_title: str,
    used_year: int | None,
    used_mt: str,
    used_season: int | None,
) -> dict[str, Any]:
    data = value if isinstance(value, dict) else {}
    return {
        "used_title": str(data.get("used_title") or used_title or ""),
        "used_year": (_safe_int_or_none(data.get("used_year")) if data.get("used_year") is not None else used_year),
        "used_mt": str(data.get("used_mt") or used_mt or ""),
        "used_season": (_safe_int_or_none(data.get("used_season")) if data.get("used_season") is not None else used_season),
    }


def candidate_build_context_from_payload(payload: dict[str, Any]) -> CandidateBuildContext:
    data = payload if isinstance(payload, dict) else {}
    force_mt = str(data.get("force_mt") or "").strip() or None
    cached_strong = data.get("cached_strong") if isinstance(data.get("cached_strong"), dict) else None
    cached_weak = data.get("cached_weak") if isinstance(data.get("cached_weak"), dict) else None
    try:
        evidence_level = int(data.get("evidence_level") or 0)
    except (TypeError, ValueError):
        evidence_level = 0

    return CandidateBuildContext(
        q_title=str(data.get("q_title") or ""),
        q_year=_safe_int_or_none(data.get("q_year")),
        used_title=str(data.get("used_title") or ""),
        used_year=_safe_int_or_none(data.get("used_year")),
        used_mt=str(data.get("used_mt") or ""),
        used_season=_safe_int_or_none(data.get("used_season")),
        force_mt=force_mt,
        selected_hints=_payload_list(data.get("selected_hints")),
        has_main_hint=bool(data.get("has_main_hint")),
        cached_strong=cached_strong,
        cached_weak=cached_weak,
        evidence_level=evidence_level,
        evidence_level_desc=str(data.get("evidence_level_desc") or ""),
        count_mismatch=bool(data.get("count_mismatch")),
    )


def build_candidate_build_context_payload(**kwargs: Any) -> dict[str, Any]:
    payload = dict(kwargs)
    if payload.get("used_title") is None:
        payload["used_title"] = payload.get("q_title")
    if payload.get("used_year") is None:
        payload["used_year"] = payload.get("q_year")
    if payload.get("used_mt") is None:
        payload["used_mt"] = payload.get("force_mt")
    if payload.get("used_season") is None:
        payload["used_season"] = payload.get("season_hint_eff")

    state = candidate_build_context_from_payload(payload)
    return {
        "q_title": state.q_title,
        "q_year": state.q_year,
        "used_title": state.used_title,
        "used_year": state.used_year,
        "used_mt": state.used_mt,
        "used_season": state.used_season,
        "force_mt": state.force_mt,
        "selected_hints": list(state.selected_hints),
        "has_main_hint": state.has_main_hint,
        "cached_strong": state.cached_strong,
        "cached_weak": state.cached_weak,
        "evidence_level": state.evidence_level,
        "evidence_level_desc": state.evidence_level_desc,
        "count_mismatch": state.count_mismatch,
    }


def tmdb_candidate_pack_from_payload(payload: dict[str, Any]) -> TmdbCandidatePackState:
    data = payload if isinstance(payload, dict) else {}
    hint_src_payload = data.get("hint_src")
    used_season = _safe_int_or_none(data.get("used_season"))
    used_title = str(data.get("used_title") or "")
    used_year = _safe_int_or_none(data.get("used_year"))
    used_mt = str(data.get("used_mt") or "")

    return TmdbCandidatePackState(
        cands_all=_payload_list(data.get("cands_all")),
        cands_show=_payload_list(data.get("cands_show")),
        used_season=used_season,
        used_title=used_title,
        used_year=used_year,
        used_mt=used_mt,
        selected_hints=_payload_list(data.get("selected_hints")),
        hint_src=dict(hint_src_payload) if isinstance(hint_src_payload, dict) else {},
        has_main_hint=bool(data.get("has_main_hint")),
        skip_stage_b_reason=str(data.get("skip_stage_b_reason") or ""),
        locked=bool(data.get("locked")),
        locked_tmdb_id=_safe_int_or_none(data.get("locked_tmdb_id")),
        lock_reason=str(data.get("lock_reason") or ""),
        lock_external_id=str(data.get("lock_external_id") or ""),
        lock_provider=str(data.get("lock_provider") or ""),
        lock_stage=str(data.get("lock_stage") or ""),
        decision_name=str(data.get("decision_name") or ""),
        auto_pick=bool(data.get("auto_pick")),
        used_match_context=_normalize_used_match_context(
            data.get("used_match_context"),
            used_title=used_title,
            used_year=used_year,
            used_mt=used_mt,
            used_season=used_season,
        ),
    )


def build_tmdb_candidate_payload(**kwargs: Any) -> dict[str, Any]:
    state = tmdb_candidate_pack_from_payload(kwargs)
    decision_payload: ShareResolverDecisionPayload = {
        "decision_name": state.decision_name,
        "auto_pick": state.auto_pick,
        "used_match_context": dict(state.used_match_context),
    }
    return {
        "cands_all": list(state.cands_all),
        "cands_show": list(state.cands_show),
        "used_season": state.used_season,
        "used_title": state.used_title,
        "used_year": state.used_year,
        "used_mt": state.used_mt,
        "selected_hints": list(state.selected_hints),
        "hint_src": dict(state.hint_src),
        "has_main_hint": state.has_main_hint,
        "skip_stage_b_reason": state.skip_stage_b_reason,
        "locked": state.locked,
        "locked_tmdb_id": state.locked_tmdb_id,
        "lock_reason": state.lock_reason,
        "lock_external_id": state.lock_external_id,
        "lock_provider": state.lock_provider,
        "lock_stage": state.lock_stage,
        "decision_name": decision_payload["decision_name"],
        "auto_pick": decision_payload["auto_pick"],
        "used_match_context": dict(decision_payload["used_match_context"]),
    }


def finalize_branch_state_from_payload(payload: dict[str, Any]) -> FinalizeBranchState:
    data = payload if isinstance(payload, dict) else {}
    out = data.get("out") if isinstance(data.get("out"), dict) else {}
    picked = data.get("picked") if isinstance(data.get("picked"), dict) else None

    return FinalizeBranchState(
        kind=str(data.get("kind") or ""),
        out=out,
        note=str(data.get("note") or ""),
        from_source=str(data.get("from_source") or ""),
        used_title=str(data.get("used_title") or ""),
        used_year=_safe_int_or_none(data.get("used_year")),
        used_mt=str(data.get("used_mt") or ""),
        used_season=_safe_int_or_none(data.get("used_season")),
        cands_all=_payload_list(data.get("cands_all")),
        cands_show=_payload_list(data.get("cands_show")),
        picked=picked,
        ok_pick=bool(data.get("ok_pick")),
        auto_strength=str(data.get("auto_strength") or ""),
        decision=str(data.get("decision") or ""),
        decision_code=str(data.get("decision_code") or ""),
        finish_tmdb_id=_safe_int_or_none(data.get("finish_tmdb_id")),
        finish_media_type=str(data.get("finish_media_type") or ""),
        tmdb_id=_safe_int_or_none(data.get("tmdb_id")),
        media_type=str(data.get("media_type") or ""),
    )


def build_finalize_branch_payload(**kwargs: Any) -> dict[str, Any]:
    state = finalize_branch_state_from_payload(kwargs)
    return {
        "kind": state.kind,
        "out": dict(state.out),
        "note": state.note,
        "from_source": state.from_source,
        "used_title": state.used_title,
        "used_year": state.used_year,
        "used_mt": state.used_mt,
        "used_season": state.used_season,
        "cands_all": list(state.cands_all),
        "cands_show": list(state.cands_show),
        "picked": (dict(state.picked) if isinstance(state.picked, dict) else None),
        "ok_pick": state.ok_pick,
        "auto_strength": state.auto_strength,
        "decision": state.decision,
        "decision_code": state.decision_code,
        "finish_tmdb_id": state.finish_tmdb_id,
        "finish_media_type": state.finish_media_type,
        "tmdb_id": state.tmdb_id,
        "media_type": state.media_type,
    }


@dataclass(slots=True)
class CandidateDecisionState:
    ok_pick: bool = False
    picked: dict[str, Any] | None = None
    auto_strength: str = ""
    decision: str = ""
    decision_code: str = ""
    cands_all: list[dict[str, Any]] = field(default_factory=list)
    auto_score: float = 0.0
    auto_cov: float = 0.0
    auto_gap: float = 0.0
    gated: bool = False
    evidence_level: int = 2
    evidence_level_desc: str = ""
    strong_eq: bool = False
    weak_single_auto_sub: bool = False


def candidate_decision_state_from_payload(payload: dict[str, Any]) -> CandidateDecisionState:
    data = payload if isinstance(payload, dict) else {}
    picked = data.get("picked") if isinstance(data.get("picked"), dict) else None
    decision_code = str(data.get("decision_code") or "")
    try:
        auto_score = float(data.get("auto_score") or 0.0)
    except (TypeError, ValueError):
        auto_score = 0.0
    try:
        auto_cov = float(data.get("auto_cov") or 0.0)
    except (TypeError, ValueError):
        auto_cov = 0.0
    try:
        auto_gap = float(data.get("auto_gap") or 0.0)
    except (TypeError, ValueError):
        auto_gap = 0.0
    try:
        evidence_level = int(data.get("evidence_level") or 0)
    except (TypeError, ValueError):
        evidence_level = 0

    return CandidateDecisionState(
        ok_pick=bool(data.get("ok_pick")),
        picked=picked,
        auto_strength=str(data.get("auto_strength") or ""),
        decision=str(data.get("decision") or ""),
        decision_code=decision_code,
        cands_all=_payload_list(data.get("cands_all")),
        auto_score=auto_score,
        auto_cov=auto_cov,
        auto_gap=auto_gap,
        gated=bool(data.get("gated")),
        evidence_level=evidence_level,
        evidence_level_desc=str(data.get("evidence_level_desc") or ""),
        strong_eq=decision_code == "AUTO_BIND_STRONG_EQ",
        weak_single_auto_sub=decision_code == "AUTO_SUBSCRIBE_WEAK_SINGLE",
    )


def build_candidate_decision_payload(**kwargs: Any) -> dict[str, Any]:
    state = candidate_decision_state_from_payload(kwargs)
    return {
        "ok_pick": state.ok_pick,
        "picked": (dict(state.picked) if isinstance(state.picked, dict) else None),
        "auto_strength": state.auto_strength,
        "decision": state.decision,
        "decision_code": state.decision_code,
        "cands_all": list(state.cands_all),
        "auto_score": state.auto_score,
        "auto_cov": state.auto_cov,
        "auto_gap": state.auto_gap,
        "gated": state.gated,
        "evidence_level": state.evidence_level,
        "evidence_level_desc": state.evidence_level_desc,
    }


def build_hint_pack_result_payload(**kwargs: Any) -> dict[str, Any]:
    state = hint_pack_state_from_payload(kwargs)
    merged = dict(kwargs)
    merged.update(
        {
            "clean_title": state.clean_title,
            "q_title": state.q_title,
            "q_year": state.q_year,
            "selected_hints": list(state.selected_hints),
            "has_main_hint": state.has_main_hint,
        }
    )
    return merged


def hint_pack_state_from_payload(payload: dict[str, Any]) -> HintPackState:
    data = payload if isinstance(payload, dict) else {}
    try:
        clean_conf = float(data.get("clean_conf") or 0.0)
    except (TypeError, ValueError):
        clean_conf = 0.0
    try:
        standard_rate = float(data.get("standard_rate") or 0.0)
    except (TypeError, ValueError):
        standard_rate = 0.0
    try:
        episode_dup_count = int(data.get("episode_dup_count") or 0)
    except (TypeError, ValueError):
        episode_dup_count = 0
    try:
        video_count = int(data.get("video_count") or 0)
    except (TypeError, ValueError):
        video_count = 0
    try:
        evidence_level = int(data.get("evidence_level") or 0)
    except (TypeError, ValueError):
        evidence_level = 0

    force_mt = str(data.get("force_mt") or "").strip() or None
    clean_media_hint = str(data.get("clean_media_hint") or "").strip() or None

    return HintPackState(
        hints_main=_payload_list(data.get("hints_main")),
        hints_msg=_payload_list(data.get("hints_msg")),
        hints_extra=_payload_list(data.get("hints_extra")),
        hints2=_payload_list(data.get("hints2")),
        q_title=str(data.get("q_title") or ""),
        q_year=data.get("q_year"),
        tvish=bool(data.get("tvish")),
        season_hint_eff=data.get("season_hint_eff"),
        force_mt=force_mt,
        clean_title=str(data.get("clean_title") or ""),
        clean_year=data.get("clean_year"),
        clean_conf=clean_conf,
        clean_media_hint=clean_media_hint,
        standard_rate=standard_rate,
        episode_set=_payload_list(data.get("episode_set")),
        episode_best_files=_payload_list(data.get("episode_best_files")),
        episode_dup_count=episode_dup_count,
        count_mismatch=bool(data.get("count_mismatch")),
        share_title=str(data.get("share_title") or ""),
        filename=str(data.get("filename") or ""),
        hint_name=str(data.get("hint_name") or ""),
        dir_path=_payload_list(data.get("dir_path")),
        video_samples=_payload_list(data.get("video_samples")),
        video_count=video_count,
        vc_reliable=bool(data.get("vc_reliable")),
        evidence_temp_unavailable=bool(data.get("evidence_temp_unavailable")),
        evidence_weak=bool(data.get("evidence_weak")),
        evidence_level=evidence_level,
        evidence_level_desc=str(data.get("evidence_level_desc") or ""),
        selected_hints=_payload_list(data.get("selected_hints")),
        has_main_hint=bool(data.get("has_main_hint")),
    )


def build_share_evidence_result_payload(**kwargs: Any) -> dict[str, Any]:
    state = share_evidence_state_from_payload(kwargs)
    merged = dict(kwargs)
    merged.update(
        {
            "file_sig": state.file_sig,
            "reason": state.reason,
            "reason_code": state.reason_code,
        }
    )
    return merged


def share_evidence_state_from_payload(payload: dict[str, Any]) -> ShareEvidenceState:
    data = payload if isinstance(payload, dict) else {}
    best_payload = data.get("best")
    best: dict[str, Any] = best_payload if isinstance(best_payload, dict) else {}
    try:
        video_count = int(best.get("video_count") or 0)
    except (TypeError, ValueError):
        video_count = 0

    return ShareEvidenceState(
        ok=bool(data.get("ok")),
        best=best,
        share_title=str(best.get("share_title") or ""),
        filename=str(best.get("filename") or ""),
        hint_name=str(best.get("hint_name") or ""),
        dir_path=_payload_list(best.get("dir_path")),
        video_samples=_payload_list(best.get("video_samples")),
        video_file_names=_payload_list(best.get("video_file_names")),
        video_files=_payload_list(best.get("video_files")),
        video_count=video_count,
        vc_reliable=bool(best.get("vc_reliable")),
        file_sig=str(data.get("file_sig") or ""),
        temp_unavailable=bool(data.get("temp_unavailable")),
        evidence_weak=bool(data.get("evidence_weak")),
        fallback=bool(best.get("fallback")),
        reason=str(data.get("reason") or ""),
        reason_code=str(data.get("reason_code") or ""),
        error=data.get("error"),
    )


__all__ = [
    "CandidateBuildContext",
    "CandidateDecisionState",
    "FinalizeBranchState",
    "HintPackState",
    "ResolveShareCommand",
    "ResolveShareState",
    "ShareEvidenceState",
    "TmdbCandidatePackState",
    "build_candidate_build_context_payload",
    "build_candidate_decision_payload",
    "build_finalize_branch_payload",
    "build_hint_pack_result_payload",
    "build_share_evidence_result_payload",
    "build_tmdb_candidate_payload",
    "candidate_build_context_from_payload",
    "candidate_decision_state_from_payload",
    "finalize_branch_state_from_payload",
    "hint_pack_state_from_payload",
    "share_evidence_state_from_payload",
    "tmdb_candidate_pack_from_payload",
]
