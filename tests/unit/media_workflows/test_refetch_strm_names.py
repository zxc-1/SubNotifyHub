import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry
from services.media_workflows.strm.generator import _organized_filename


def test_refetch_organized_strm_uses_temporary_suffix_without_changing_template():
    profile = {"filename_template": "{title}.S{season:02d}E{episode:02d}", "refetch_suffix": ".refetch-12345678"}
    match = {"media_type": "tv", "evidence": {"canonical": {"title": "Show"}}, "episodes": [{"season": 1, "episode": 2}]}
    source = CloudEntry("binding", "id", "root", "Show.S01E02.mkv", False, 4, "a" * 40, None, None)
    assert _organized_filename(profile, match, source) == "Show.S01E02.refetch-12345678.strm"


@pytest.mark.parametrize("suffix", ["../outside", ".refetch-x", ".refetch-" + "a" * 65])
def test_refetch_suffix_rejects_unsafe_or_unbounded_values(suffix):
    profile = {"filename_template": "{title}", "refetch_suffix": suffix}
    match = {"media_type": "movie", "evidence": {"canonical": {"title": "Film"}}, "episodes": []}
    source = CloudEntry("binding", "id", "root", "Film.mkv", False, 4, "a" * 40, None, None)
    with pytest.raises(MediaWorkflowError):
        _organized_filename(profile, match, source)
