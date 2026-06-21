from services.dedup.models.clean import CleanResult


def test_clean_result_from_dict_does_not_mutate_input_payload() -> None:
    payload = {
        "success_count": 1,
        "failed_count": 0,
        "skipped_count": 0,
        "released_size": 1024,
        "file_details": [
            {
                "file_id": "f1",
                "path": "/media/a.mkv",
                "name": "a.mkv",
                "size": 1024,
                "status": "success",
                "reason": "",
            }
        ],
    }

    result = CleanResult.from_dict(payload)

    assert payload["file_details"][0]["file_id"] == "f1"
    assert result.file_details[0].file_id == "f1"

    result_again = CleanResult.from_dict(payload)
    assert result_again.file_details[0].file_id == "f1"
