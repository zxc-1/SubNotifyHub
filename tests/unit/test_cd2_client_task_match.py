from integrations.cd2_client import Cd2Client, Cd2Config, _find_in_list


def test_find_in_list_matches_task_id_case_insensitive_for_infohash() -> None:
    resp = {
        "items": [
            {"infoHash": "ABCDEF1234567890ABCDEF1234567890ABCDEF12", "status": "success"},
        ]
    }

    found = _find_in_list(resp, "abcdef1234567890abcdef1234567890abcdef12")

    assert found is not None
    assert found["status"] == "success"


def test_cd2_file_to_dict_string_isdir_true_is_dir() -> None:
    client = Cd2Client(Cd2Config(mode="cloudapi", base_url="http://x"))
    out = client._file_to_dict({"isDir": "true", "id": 1, "name": "dir-a"}, "/dir-a")
    assert out["is_dir"] is True
