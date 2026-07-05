"""Central registry for callback_data prefixes.

All callback_data prefixes should be defined here to avoid drift between flows.

Guideline:
- Treat prefixes as public API. Avoid underscore/private prefix names.
- Feature modules may re-export a subset for backward compatibility.
"""

from __future__ import annotations

from enum import StrEnum


class CBPrefix(StrEnum):
    # Core menus
    MENU = "tgm:"
    PICK = "tgp:"

    # Account
    ACC = "acc:"

    # HTTP-other flow
    HTTP_OTHER = "tgh:"

    # Netdisk Rapid
    RAPID = "rapid:"

    # TypeHub (multi-type disambiguation)
    TYPE_HUB = "tghub:"

    # Cloud115 flows
    C115_QR = "115qr:"
    C115_QRSEL = "115qrs:"
    C115_DIR = "115dir:"
    C115_OFFDIR = "115offdir:"
    C115_DUP = "115dup:"
    C115_COPY = "115copy:"
    C115_FILE = "115file:"

    # Jobs
    JOB = "job:"
    HOTLIST = "dbl:"  # douban hotlist

    # Crawler (admin crawler UI integration)
    CRAWLER = "tgc:"

    # HDHive
    HDHIVE = "hdhive:"
