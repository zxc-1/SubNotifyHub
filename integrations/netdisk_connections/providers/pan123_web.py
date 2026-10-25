from __future__ import annotations

import datetime as dt
import secrets
import zlib
from collections.abc import Mapping


def signed_query(path: str, values: Mapping[str, object]) -> dict[str, object]:
    query = {str(key): value for key, value in values.items()}
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
    timestamp = str(int(now.timestamp()))
    random_value = str(secrets.randbelow(10_000_000))
    table = "adefghlmyijnopkqrstubcvwsz"
    encoded_minute = "".join(table[int(char)] for char in now.strftime("%Y%m%d%H%M"))
    time_sign = str(zlib.crc32(encoded_minute.encode()) & 0xFFFFFFFF)
    data = "|".join((timestamp, random_value, path, "web", "3", time_sign))
    data_sign = str(zlib.crc32(data.encode()) & 0xFFFFFFFF)
    query[time_sign] = f"{timestamp}-{random_value}-{data_sign}"
    return query
