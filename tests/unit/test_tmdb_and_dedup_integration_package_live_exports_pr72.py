from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
DEDUP_INTEGRATIONS_INIT = ROOT / "services/dedup/integrations/__init__.py"
DOMAIN_TMDB_INIT = ROOT / "domain/tmdb_match/__init__.py"
INTEGRATIONS_TMDB_INIT = ROOT / "integrations/tmdb_match/__init__.py"


def _load_module(module_name: str, file_path: Path, package_name: str, monkeypatch, extra_modules: dict[str, ModuleType]) -> ModuleType:
    module = ModuleType(module_name)
    module.__file__ = str(file_path)
    module.__package__ = package_name

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, module_name, module)
    for name, value in extra_modules.items():
        if name == module_name:
            continue
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(file_path.read_text(encoding="utf-8"), str(file_path), "exec"), module.__dict__)
    return module


def test_tmdb_and_dedup_integration_packages_follow_live_exports(monkeypatch) -> None:
    services_pkg = ModuleType("services")
    services_pkg.__path__ = []  # type: ignore[attr-defined]
    dedup_pkg = ModuleType("services.dedup")
    dedup_pkg.__path__ = []  # type: ignore[attr-defined]
    dedup_integrations_pkg = ModuleType("services.dedup.integrations")
    dedup_integrations_pkg.__path__ = []  # type: ignore[attr-defined]
    cloud115_ops = ModuleType("services.dedup.integrations.cloud115_ops")
    cloud115_ops.Cloud115FileOps = object()
    cloud115_ops.get_cloud115_ops = object()

    domain_pkg = ModuleType("domain")
    domain_pkg.__path__ = []  # type: ignore[attr-defined]
    tmdb_domain_pkg = ModuleType("domain.tmdb_match")
    tmdb_domain_pkg.__path__ = []  # type: ignore[attr-defined]
    autopick = ModuleType("domain.tmdb_match.autopick")
    autopick.should_auto_pick = object()
    fingerprint = ModuleType("domain.tmdb_match.fingerprint")
    fingerprint.make_series_fingerprints = object()
    fingerprint.make_title_fingerprint = object()
    norm = ModuleType("domain.tmdb_match.norm")
    norm.extract_tmdb_id_from_text = object()
    norm.normalize_title = object()
    norm.zh_to_simplified = object()
    norm.zh_to_traditional = object()
    norm.zh_variants = object()
    scoring = ModuleType("domain.tmdb_match.scoring")
    scoring.score_candidate = object()
    scoring.score_candidate_meta = object()
    similarity = ModuleType("domain.tmdb_match.similarity")
    similarity.compute_idf_weights = object()
    similarity.key_tokens = object()
    similarity.match_meta = object()
    similarity.title_similarity = object()
    types_mod = ModuleType("domain.tmdb_match.types")
    types_mod.Candidate = object()

    integrations_pkg = ModuleType("integrations")
    integrations_pkg.__path__ = []  # type: ignore[attr-defined]
    tmdb_integrations_pkg = ModuleType("integrations.tmdb_match")
    tmdb_integrations_pkg.__path__ = []  # type: ignore[attr-defined]
    tmdb_match = ModuleType("integrations.tmdb_match.tmdb_match")
    for name in [
        "IMDB_ID_RE",
        "Candidate",
        "detect_tv_hint",
        "dump_candidates_for_storage",
        "extract_imdb_id_from_text",
        "extract_tmdb_id_from_text",
        "fetch_tmdb_alias_titles",
        "fetch_tmdb_detail",
        "fetch_tv_season_episode_count",
        "find_by_external_id",
        "guess_tmdb_from_filename",
        "has_tv_hints",
        "load_candidates_from_storage",
        "logger",
        "make_series_fingerprints",
        "make_title_fingerprint",
        "normalize_title",
        "parse_title_year_from_filename",
        "score_candidate",
        "score_candidate_meta",
        "search_candidates_via_tmdb",
        "should_auto_pick",
    ]:
        setattr(tmdb_match, name, object())

    extra = {
        "services": services_pkg,
        "services.dedup": dedup_pkg,
        "services.dedup.integrations": dedup_integrations_pkg,
        "services.dedup.integrations.cloud115_ops": cloud115_ops,
        "domain": domain_pkg,
        "domain.tmdb_match": tmdb_domain_pkg,
        "domain.tmdb_match.autopick": autopick,
        "domain.tmdb_match.fingerprint": fingerprint,
        "domain.tmdb_match.norm": norm,
        "domain.tmdb_match.scoring": scoring,
        "domain.tmdb_match.similarity": similarity,
        "domain.tmdb_match.types": types_mod,
        "integrations": integrations_pkg,
        "integrations.tmdb_match": tmdb_integrations_pkg,
        "integrations.tmdb_match.tmdb_match": tmdb_match,
    }

    dedup_integrations_init = _load_module(
        "services.dedup.integrations",
        DEDUP_INTEGRATIONS_INIT,
        "services.dedup.integrations",
        monkeypatch,
        extra,
    )
    domain_tmdb_init = _load_module("domain.tmdb_match", DOMAIN_TMDB_INIT, "domain.tmdb_match", monkeypatch, extra)
    integrations_tmdb_init = _load_module(
        "integrations.tmdb_match",
        INTEGRATIONS_TMDB_INIT,
        "integrations.tmdb_match",
        monkeypatch,
        extra,
    )

    initial_normalize_title = norm.normalize_title
    initial_score_candidate = scoring.score_candidate
    initial_should_auto_pick = autopick.should_auto_pick

    new_cloud115_ops = object()
    new_get_cloud115_ops = object()
    cloud115_ops.Cloud115FileOps = new_cloud115_ops
    cloud115_ops.get_cloud115_ops = new_get_cloud115_ops

    new_normalize_title = object()
    new_score_candidate = object()
    new_should_auto_pick = object()
    norm.normalize_title = new_normalize_title
    scoring.score_candidate = new_score_candidate
    autopick.should_auto_pick = new_should_auto_pick

    new_detect_tv_hint = object()
    new_fetch_detail = object()
    new_logger = object()
    tmdb_match.detect_tv_hint = new_detect_tv_hint
    tmdb_match.fetch_tmdb_detail = new_fetch_detail
    tmdb_match.logger = new_logger

    assert dedup_integrations_init.Cloud115FileOps is new_cloud115_ops
    assert dedup_integrations_init.get_cloud115_ops is new_get_cloud115_ops
    assert domain_tmdb_init.normalize_title is initial_normalize_title
    assert domain_tmdb_init.score_candidate is initial_score_candidate
    assert domain_tmdb_init.should_auto_pick is initial_should_auto_pick
    assert integrations_tmdb_init.detect_tv_hint is new_detect_tv_hint
    assert integrations_tmdb_init.fetch_tmdb_detail is new_fetch_detail
    assert integrations_tmdb_init.logger is new_logger


def test_tmdb_and_dedup_integration_package_sources_do_not_keep_static_re_exports() -> None:
    dedup_source = DEDUP_INTEGRATIONS_INIT.read_text(encoding="utf-8")
    domain_source = DOMAIN_TMDB_INIT.read_text(encoding="utf-8")
    integrations_source = INTEGRATIONS_TMDB_INIT.read_text(encoding="utf-8")

    assert "from .cloud115_ops import (" not in dedup_source
    assert "def __getattr__(" not in domain_source
    assert "import_module(" not in domain_source
    assert "def __getattribute__(" not in domain_source
    assert "sys.modules[__name__].__class__" not in domain_source
    assert "__class__ =" not in domain_source
    assert "from .tmdb_match import (" not in integrations_source
