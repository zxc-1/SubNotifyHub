from __future__ import annotations

"""Share feature public API.

This module is intentionally kept as a thin compatibility facade.
Historically it grew very large; the implementation has been split into
smaller modules under `tg_bot.features.share`:

- share_signatures.py: share snapshot signature helpers
- share_format.py: pure text/HTML formatting helpers
- share_ui.py: inline keyboard building
- share_mh.py: MediaHelp subscription update helpers
- handlers.py: orchestration (handle_share_link)

External callers should continue importing from this module for backward
compatibility.
"""

from core.logging import get_biz_logger
biz = get_biz_logger(__name__)

from ports.settings_provider import get_settings

from integrations.share115 import Share115Client, parse_share_url, resolve_best_video_for_share

from forward_bridge.http_client import have_token
from forward_bridge.models import ForwardSubscribePayload
from forward_bridge.subscriptions import (
    SUB_CACHE,
    build_subscribe_payload,
    create_mediahelp_sub_task,
    parse_selected_seasons,
    refresh_sub_cache,
)

from tg_bot.common.patterns import TMDB_EXPLICIT_RE
from ...storage import (
    cleanup_pending,
    create_pending_choice,
    delete_mapping,
    delete_pending_choice,
    get_mapping,
    get_series_mapping,
    get_title_mapping,
    get_pending_choice,
    init_db,
    upsert_mapping,
    upsert_series_mapping,
    upsert_title_mapping,
)
from ports.tg_bot_api import (
    tg_answer_callback,
    tg_edit_message,
    tg_edit_message_kb,
    tg_clear_keyboard,
    tg_send_message,
    tg_send_message_ret,
)
from ...common.outmsg import TgOutMessage
from integrations.tmdb_match import (
    Candidate,
    score_candidate,
    score_candidate_meta,
    detect_tv_hint,
    extract_tmdb_id_from_text,
    extract_imdb_id_from_text,
    find_by_external_id,
    fetch_tmdb_detail,
    guess_tmdb_from_filename,
    parse_title_year_from_filename,
    make_series_fingerprints,
    make_title_fingerprint,
    normalize_title,
)

# Re-export split-out helpers
from .share_signatures import compute_share_file_sig_v1, compute_share_file_sig_v2, compute_share_file_sig
from .share_format import (
    _human_media_type,
    _fmt_year,
    _fmt_season,
    _render_share_receipt,
    _format_candidate_line,
    _to_int,
    _extract_share_fragment_hint,
)
from .share_ui import _build_pick_keyboard, CB_PREFIX
from .share_mh import _mh_update_subscription_and_add_link
from .share_usecase import handle_share_link

