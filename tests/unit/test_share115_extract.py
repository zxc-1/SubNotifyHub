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
