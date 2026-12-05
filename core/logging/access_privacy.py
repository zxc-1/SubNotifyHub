import logging


class MediaPlaybackAccessFilter(logging.Filter):
    """Uvicorn records the raw request target, including signed playback grants."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
            target = args[2]
            if target.startswith("/media/play/"):
                record.args = (*args[:2], target.partition("?")[0], *args[3:])
        return True


media_playback_access_filter = MediaPlaybackAccessFilter()
