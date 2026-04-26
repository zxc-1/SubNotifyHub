from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
TMDB_INIT = ROOT / "domain/tmdb_match/__init__.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _make_module(name: str, **attrs: object) -> ModuleType:
    module = ModuleType(name)
    for attr_name, attr_value in attrs.items():
        setattr(module, attr_name, attr_value)
    return module


def _load_tmdb_match_with_fake_modules(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    modules = {
        "domain": _make_package("domain"),
        "domain.tmdb_match": _make_package("domain.tmdb_match"),
        "domain.tmdb_match.autopick": _make_module("domain.tmdb_match.autopick", should_auto_pick=object()),
        "domain.tmdb_match.fingerprint": _make_module(
            "domain.tmdb_match.fingerprint",
            make_series_fingerprints=object(),
            make_title_fingerprint=object(),
        ),
        "domain.tmdb_match.norm": _make_module(
            "domain.tmdb_match.norm",
            extract_tmdb_id_from_text=object(),
            normalize_title=object(),
            zh_to_simplified=object(),
            zh_to_traditional=object(),
            zh_variants=object(),
        ),
        "domain.tmdb_match.scoring": _make_module(
            "domain.tmdb_match.scoring",
            score_candidate=object(),
            score_candidate_meta=object(),
        ),
        "domain.tmdb_match.similarity": _make_module(
            "domain.tmdb_match.similarity",
            compute_idf_weights=object(),
            key_tokens=object(),
            match_meta=object(),
            title_similarity=object(),
        ),
        "domain.tmdb_match.types": _make_module("domain.tmdb_match.types", Candidate=object()),
    }
    package = ModuleType("domain.tmdb_match")
    package.__file__ = str(TMDB_INIT)
    package.__package__ = "domain.tmdb_match"
    package.__path__ = []  # type: ignore[attr-defined]

    sys_modules = __import__("sys").modules
    for module_name, module in modules.items():
        monkeypatch.setitem(sys_modules, module_name, module)
    monkeypatch.setitem(sys_modules, "domain.tmdb_match", package)

    exec(compile(TMDB_INIT.read_text(encoding="utf-8"), str(TMDB_INIT), "exec"), package.__dict__)
    modules["domain.tmdb_match"] = package
    return package, modules


def test_domain_tmdb_barrel_r2_contract_has_no_dynamic_getattr_proxy() -> None:
    source = TMDB_INIT.read_text(encoding="utf-8")

    assert "from importlib import import_module" not in source
    assert "import_module(" not in source
    assert "def __getattr__(" not in source
    assert "def __getattribute__(" not in source
    assert "sys.modules[__name__].__class__" not in source
    assert "__class__ =" not in source
    assert "__import__(" not in source
    assert "ModuleType" not in source


def test_domain_tmdb_barrel_r2_contract_uses_explicit_canonical_bindings(monkeypatch) -> None:
    package, modules = _load_tmdb_match_with_fake_modules(monkeypatch)

    assert package.Candidate is modules["domain.tmdb_match.types"].Candidate
    assert package.normalize_title is modules["domain.tmdb_match.norm"].normalize_title
    assert package.make_title_fingerprint is modules["domain.tmdb_match.fingerprint"].make_title_fingerprint
    assert package.title_similarity is modules["domain.tmdb_match.similarity"].title_similarity
    assert package.score_candidate is modules["domain.tmdb_match.scoring"].score_candidate
    assert package.should_auto_pick is modules["domain.tmdb_match.autopick"].should_auto_pick


def test_domain_tmdb_barrel_r2_contract_does_not_expose_integration_owner() -> None:
    assert "integrations.tmdb_match" not in TMDB_INIT.read_text(encoding="utf-8")
