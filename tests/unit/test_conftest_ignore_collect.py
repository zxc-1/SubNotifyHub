"""tests/conftest.py 的 pytest_ignore_collect 不能挡住 pytest 自带的忽略规则。

这个钩子取第一个非 None 的返回值，conftest 的实现先于 pytest 内置实现执行；
conftest 返回 False 等于"强制收集"，--ignore / --ignore-glob / collect_ignore / norecursedirs 都会失效。
"""

import sys
from pathlib import Path

import pytest

THIS_FILE = Path(__file__).resolve()
IGNORABLE_PATHS = [
    pytest.param(THIS_FILE, id="file"),
    pytest.param(THIS_FILE.parent, id="dir"),
    pytest.param(THIS_FILE.parents[2] / "conftest_ignore_probe.py", id="outside_tests"),
]


def _ignore_collect(config: pytest.Config, path: Path, hypothesis_state: str) -> bool | None:
    with pytest.MonkeyPatch.context() as mp:
        if hypothesis_state == "missing":
            # sys.modules 里放 None，import 会抛 ModuleNotFoundError，等同于没装这个依赖。
            mp.setitem(sys.modules, "hypothesis", None)
        return config.hook.pytest_ignore_collect(collection_path=path, config=config)


@pytest.mark.parametrize("hypothesis_state", ["installed", "missing"])
@pytest.mark.parametrize("path", IGNORABLE_PATHS)
def test_ignore_option_excludes_path(pytestconfig: pytest.Config, monkeypatch: pytest.MonkeyPatch, path: Path, hypothesis_state: str) -> None:
    monkeypatch.setattr(pytestconfig.option, "ignore", [str(path)])

    assert _ignore_collect(pytestconfig, path, hypothesis_state) is True


@pytest.mark.parametrize("hypothesis_state", ["installed", "missing"])
def test_file_is_collected_without_ignore_option(pytestconfig: pytest.Config, monkeypatch: pytest.MonkeyPatch, hypothesis_state: str) -> None:
    monkeypatch.setattr(pytestconfig.option, "ignore", None)

    assert not _ignore_collect(pytestconfig, THIS_FILE, hypothesis_state)


def test_property_tests_are_skipped_when_dependency_missing(pytestconfig: pytest.Config) -> None:
    path = THIS_FILE.parents[1] / "property" / "test_example_properties.py"

    assert _ignore_collect(pytestconfig, path, "missing") is True
