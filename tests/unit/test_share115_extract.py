import pytest

from integrations.share115.share115_extract import extract_share_files


def test_extract_share_files_does_not_force_plain_file_without_extension_to_directory() -> None:
    payload = {
        "data": {
            "list": [
                {"n": "README", "fid": "123", "s": 128},
            ]
        }
    }

    files = extract_share_files(payload)

    assert len(files) == 1
    assert files[0].file_id == "123"
    assert files[0].is_dir is False


def test_extract_share_files_does_not_force_non_empty_cid_only_file_to_directory() -> None:
    payload = {
        "data": {
            "list": [
                {"n": "README", "cid": "456", "s": 128},
            ]
        }
    }

    files = extract_share_files(payload)

    assert len(files) == 1
    assert files[0].file_id == "456"
    assert files[0].is_dir is False


def test_extract_share_files_honors_folder_flag_when_is_dir_string_zero() -> None:
    payload = {
        "data": {
            "list": [
                {"n": "Collection", "fid": "100", "is_dir": "0", "is_folder": 1, "s": 0},
            ]
        }
    }

    files = extract_share_files(payload)

    assert len(files) == 1
    assert files[0].file_id == "100"
    assert files[0].is_dir is True


@pytest.mark.parametrize(("folder_class", "file_class"), [(0, 1), ("0", "1")])
def test_share_snap_class_distinguishes_sized_folders_from_named_files(folder_class, file_class) -> None:
    rows = [
        {"n": "Clips.2026", "fc": folder_class, "pid": "0", "cid": "41", "s": 12345},
        {"n": "Season 2", "fc": file_class, "cid": "41", "fid": "42", "s": 7},
    ]

    files = extract_share_files({"data": {"list": rows}})

    assert [(entry.file_id, entry.is_dir) for entry in files] == [("41", True), ("42", False)]


def test_classified_file_without_its_own_id_cannot_select_its_parent() -> None:
    payload = {"data": {"list": [{"n": "Clip.mp4", "fc": 1, "cid": "41", "s": 7}]}}

    assert extract_share_files(payload) == []
