# Crawler module (SQLite)

This is a pluggable crawler subsystem for SubNotifyHub.

## Quick start

1) Enable crawler:

```bash
CRAWLER_ENABLED=1
CRAWLER_DB_PATH=/data/crawler/crawler.db
```

2) Choose sources:

```bash
CRAWLER_SOURCES=sehuatang,t66y,x1080x
```

3) Run worker process (your existing worker entrypoint). The crawler is started only when enabled.

## Local debug data rule

- 正式运行数据继续写 `data/`。
- 调试 / challenge / baseline / 联调产物一律写 `var/debug/`。

## How to add a new source

- Copy `crawler/plugins/_template.py` to `crawler/plugins/<source>.py`
- Register in `crawler/plugins/__init__.py`
- Add `<source>` to `CRAWLER_SOURCES`

## Sehuatang discover modes

- `CRAWLER_SEHUATANG_DISCOVER_MODE=stop_tid` (default): page batch crawl; plugin handles stop conditions.
- `CRAWLER_SEHUATANG_DISCOVER_MODE=by_date`: planner schedules jobs for today & yesterday; plugin stops paging when older than target date.
