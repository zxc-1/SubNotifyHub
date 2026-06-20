from core.preflight_helpers import dir_writable


def test_dir_writable_does_not_clobber_existing_probe_file(tmp_path) -> None:
    probe = tmp_path / ".__writetest__"
    probe.write_text("keep-me", encoding="utf-8")

    assert dir_writable(tmp_path) is True

    assert probe.read_text(encoding="utf-8") == "keep-me"
