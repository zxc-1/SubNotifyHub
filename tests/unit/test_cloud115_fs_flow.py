from integrations.cloud115_fs_flow import _build_downpath_item


class _Item:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


def test_build_downpath_item_string_selected_true_is_selected() -> None:
    item = {"file_id": "7", "name": "A", "is_selected": "true"}
    out = _build_downpath_item(item, 0)
    assert out.is_selected is True


def test_build_downpath_item_string_selected_false_is_not_selected() -> None:
    item = {"file_id": "7", "name": "A", "is_selected": "false"}
    out = _build_downpath_item(item, 0)
    assert out.is_selected is False
