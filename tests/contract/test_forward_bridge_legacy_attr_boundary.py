import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FORWARD_BRIDGE_DIR = PROJECT_ROOT / "forward_bridge"
LEGACY_ATTRS = (
    "MEDIAHELP_TOKEN",
    "MEDIAHELP_TOKEN_TIME",
    "MEDIAHELP_LOGIN_USERNAME",
    "MEDIAHELP_LOGIN_PASSWORD",
)


def _iter_forward_bridge_sources():
    for path in sorted(FORWARD_BRIDGE_DIR.glob("*.py")):
        if path.name == "http_client.py":
            continue
        yield path


def test_http_client_facade_keeps_legacy_attr_getattr():
    http_client_source = (FORWARD_BRIDGE_DIR / "http_client.py").read_text(encoding="utf-8")
    assert "def __getattr__(name: str):" in http_client_source


def test_forward_bridge_internal_modules_do_not_import_legacy_http_client_attrs():
    offenders = []
    for path in _iter_forward_bridge_sources():
        text = path.read_text(encoding="utf-8", errors="ignore")
        for token in LEGACY_ATTRS:
            direct_access = re.search(rf"\bhttp_client\.{token}\b", text)
            relative_import = re.search(rf"from\s+\.http_client\s+import[^\n]*\b{token}\b", text)
            absolute_import = re.search(rf"from\s+forward_bridge\.http_client\s+import[^\n]*\b{token}\b", text)
            if direct_access or relative_import or absolute_import:
                offenders.append(f"{path.name}:{token}")
    assert offenders == []


def test_forward_bridge_internal_modules_do_not_define_legacy_attr_constants():
    offenders = []
    for path in _iter_forward_bridge_sources():
        text = path.read_text(encoding="utf-8", errors="ignore")
        for token in LEGACY_ATTRS:
            if re.search(rf"^\s*{token}\s*=", text, flags=re.MULTILINE):
                offenders.append(f"{path.name}:{token}")
    assert offenders == []
