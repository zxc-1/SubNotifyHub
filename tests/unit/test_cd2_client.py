from __future__ import annotations

from types import SimpleNamespace

from integrations import cd2_client


def test_file_to_dict_treats_string_file_type_one_as_directory() -> None:
    client = cd2_client.Cd2Client(cd2_client.Cd2Config(mode="cloudapi", base_url="http://example.com"))
    item = SimpleNamespace(fileType="1", name="Folder", id="folder-1")

    out = client._file_to_dict(item, "/Folder")

    assert out["is_dir"] is True
    assert out["name"] == "Folder"
    assert out["path"] == "/Folder"


def test_response_is_success_honors_string_false_success_flag() -> None:
    assert cd2_client.response_is_success({"success": "false"}) is False
    assert cd2_client.response_is_success({"success": "0"}) is False
