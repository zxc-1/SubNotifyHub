from __future__ import annotations

from typing import Any, Callable


def init_logging(
    level_name: str,
    *,
    logging_module: Any,
    os_module: Any,
    sys_module: Any,
    env_int_func: Callable[..., int],
    get_log_file_func: Callable[[], str | None],
    get_access_log_flag_raw_func: Callable[[], str],
    style_func: Callable[[], str],
    wants_color_func: Callable[[], bool],
    console_formatter_builder: Callable[..., Any],
    file_formatter_builder: Callable[..., Any],
    attach_common_filters_func: Callable[[Any], None],
    max_level_filter_cls: Callable[[int], Any],
    min_level_filter_cls: Callable[[int], Any],
    report_diagnostic_func: Callable[[str, BaseException], None],
) -> None:
    """Initialize logging once via injected runtime dependencies."""
    level = getattr(logging_module, str(level_name or "INFO").upper(), logging_module.INFO)
    use_color = wants_color_func()

    root = logging_module.getLogger()
    root.setLevel(level)

    for handler in list(root.handlers):
        root.removeHandler(handler)

    style = style_func()
    text_formatter = console_formatter_builder(style=style, use_color=use_color)

    sh_out = logging_module.StreamHandler(stream=sys_module.stdout)
    sh_out.setLevel(level)
    sh_out.setFormatter(text_formatter)
    sh_out.addFilter(max_level_filter_cls(logging_module.WARNING))
    attach_common_filters_func(sh_out)
    root.addHandler(sh_out)

    sh_err = logging_module.StreamHandler(stream=sys_module.stderr)
    sh_err.setLevel(level)
    sh_err.setFormatter(text_formatter)
    sh_err.addFilter(min_level_filter_cls(logging_module.WARNING))
    attach_common_filters_func(sh_err)
    root.addHandler(sh_err)

    log_file = get_log_file_func()
    if log_file:
        try:
            os_module.makedirs(os_module.path.dirname(log_file) or ".", exist_ok=True)
            fh = logging_module.handlers.RotatingFileHandler(
                log_file,
                maxBytes=env_int_func("LOG_FILE_MAX_BYTES", 5242880, min_value=1024),
                backupCount=env_int_func("LOG_FILE_BACKUP", 3, min_value=0, max_value=100),
                encoding="utf-8",
            )
            fh.setLevel(level)
            fh.setFormatter(file_formatter_builder(style=style))
            attach_common_filters_func(fh)
            root.addHandler(fh)
        except Exception as exc:
            report_diagnostic_func("file.handler", exc)

    for name in ("httpx", "httpcore"):
        logging_module.getLogger(name).setLevel(logging_module.WARNING)

    for uvi_name in ("uvicorn", "uvicorn.error"):
        uvi_logger = logging_module.getLogger(uvi_name)
        uvi_logger.handlers.clear()
        uvi_logger.propagate = True

    from .access_privacy import media_playback_access_filter

    logging_module.getLogger("uvicorn.access").addFilter(media_playback_access_filter)
    access_flag = get_access_log_flag_raw_func().strip().lower()
    if access_flag in ("1", "true", "yes", "on"):
        logging_module.getLogger("uvicorn.access").setLevel(level)
    else:
        logging_module.getLogger("uvicorn.access").setLevel(logging_module.ERROR)
