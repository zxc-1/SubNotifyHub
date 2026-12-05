import pytest

from domain.media_workflows.errors import MediaWorkflowError


def test_symlink_parent_cannot_escape_allowed_root(tmp_path):
    from services.media_workflows.strm.paths import safe_output_path

    root = tmp_path / "strm"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (root / "redirect").symlink_to(outside, target_is_directory=True)
    with pytest.raises(MediaWorkflowError) as exc:
        safe_output_path(root, "redirect/movie.strm", (root,))
    assert exc.value.code == "PATH_OUTSIDE_ALLOWED_ROOT"


@pytest.mark.parametrize("relative", ["../a.strm", "/a.strm", "s/../a.strm", "s\\a.strm", "s//a.strm", "s/./a.strm"])
def test_rejects_noncanonical_relative_paths(tmp_path, relative):
    from services.media_workflows.strm.paths import safe_output_path

    with pytest.raises(MediaWorkflowError) as exc:
        safe_output_path(tmp_path, relative, (tmp_path,))
    assert exc.value.code == "PATH_OUTSIDE_ALLOWED_ROOT"


def test_path_keys_collide_on_case_and_unicode(tmp_path):
    from services.media_workflows.strm.paths import path_key

    assert path_key(tmp_path / "CAFÉ.strm") == path_key(tmp_path / "cafe\u0301.STRM")


@pytest.mark.parametrize("template", ["{title.__class__}", "{title[0]}", "{title!r}", "{season:2000d}", "{season:{episode}}"])
def test_template_rejects_uncontrolled_format(template):
    from services.media_workflows.strm.templates import validate_filename_template

    with pytest.raises(ValueError):
        validate_filename_template(template)
