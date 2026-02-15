from integrations.cd2_client import _find_in_list


def test_find_in_list_matches_task_id_case_insensitive_for_infohash() -> None:
    resp = {
        "items": [
            {"infoHash": "ABCDEF1234567890ABCDEF1234567890ABCDEF12", "status": "success"},
        ]
    }

    found = _find_in_list(resp, "abcdef1234567890abcdef1234567890abcdef12")

    assert found is not None
    assert found["status"] == "success"
