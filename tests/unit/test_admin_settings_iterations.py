from __future__ import annotations


def test_admin_pbkdf2_iterations_invalid_string_falls_back_to_default(tmp_path) -> None:
    from settings.all import Settings

    settings = Settings(
        _env_file=None,
        ADMIN_PASSWORD_FILE=str(tmp_path / "admin.json"),
        ADMIN_PBKDF2_ITERATIONS="not-an-int",  # type: ignore[arg-type]
    )

    assert settings.ADMIN_PBKDF2_ITERATIONS == 210000
