"""Extract reproducible filename evidence without guessing a catalog identity."""

import re
import unicodedata

from domain.media_workflows.library import ParsedName
from services.media_workflows.library.naming import MAX_EPISODE_RANGE_DELTA

VIDEO_EXTENSIONS = frozenset({"mkv", "mp4", "avi", "mov", "wmv", "flv", "rmvb", "webm", "ts", "m2ts", "iso", "mpg", "mpeg", "m4v"})
SUBTITLE_EXTENSIONS = frozenset({"srt", "ass", "ssa", "vtt", "sup", "sub"})
# Bare range endpoints must end a token or lead into another explicit episode.
_EPISODE_RUN = r"e\d{1,4}(?:(?:[-~.]?e\d{1,4})|(?:[-~]\d{1,4}(?!\s*[x×]\s*\d)(?=e\d|[^a-z0-9]|$)))*"
_SEASON_EPISODE_SEPARATOR = r"[\s._-]*"
_SEASON_EPISODES = re.compile(rf"(?<![a-z0-9])s(\d{{1,3}}){_SEASON_EPISODE_SEPARATOR}({_EPISODE_RUN})(?!\d)", re.I)
_EPISODES = re.compile(rf"(?<![a-z0-9])({_EPISODE_RUN})(?!\d)", re.I)
_SEASON_EPISODE = rf"s\d{{1,3}}{_SEASON_EPISODE_SEPARATOR}e\d{{1,4}}"
_CROSS_SEASON_RANGE = re.compile(rf"{_SEASON_EPISODE}\s*[-~]\s*{_SEASON_EPISODE}", re.I)
_CHINESE_DIGITS = "零一二三四五六七八九"
_CHINESE_SEASON = rf"[{_CHINESE_DIGITS[1:]}]?十[{_CHINESE_DIGITS[1:]}]?|[{_CHINESE_DIGITS}]"
_SEASON = re.compile(rf"(?:(?:season[\s._-]*|s)(\d{{1,3}})|第\s*(\d{{1,3}}|{_CHINESE_SEASON})\s*季)", re.I)
# A season stated in a file name apart from its episode marker, such as "S2 - 05" or "第二季 第05集".
_NAMED_SEASON = re.compile(rf"(?<![a-z0-9])(?:season[\s._-]*|s)(\d{{1,3}})(?![a-z0-9])|第\s*(\d{{1,3}}|{_CHINESE_SEASON})\s*季", re.I)
# Episode markers other than SxxExx, in order of preference; like a bare E05, each needs a season from the name or a folder.
_MARKED_EPISODES = (
    re.compile(rf"第\s*(\d{{1,4}}|{_CHINESE_SEASON})(?:\s*[-~]\s*(\d{{1,4}}|{_CHINESE_SEASON}))?\s*[集话話]"),
    re.compile(r"(?<![a-z0-9])(?:episode|ep)[\s._-]*(\d{1,4})(?:[\s._]*[-~][\s._]*(?:ep[\s._-]*)?(\d{1,4}))?(?:v\d)?(?![a-z0-9])", re.I),
    re.compile(r"(?<=\s)-\s*(\d{1,4})(?:v\d)?(?=$|[\s\[(（【_]|\.(?!\d))", re.I),
    re.compile(r"[\[【](\d{1,3})(?:v\d)?[\]】]", re.I),
)
# Bare frame heights written without "p" are resolutions, not episode numbers.
_RESOLUTION_HEIGHTS = frozenset({480, 576, 720})
_LEADING_GROUP = re.compile(r"^\s*(?:\[[^\]]*\]|【[^】]*】)")
_DATE = re.compile(r"(?<!\d)(?:19|20)\d{2}[.\-_/]\d{2}[.\-_/]\d{2}(?!\d)")
_YEAR = re.compile(r"(?<![\da-z])((?:19|20)\d{2})(?![\da-z])", re.I)
# Some 2K releases distinguish their files by horizontal width and soundtrack.
_WIDTH_SOUNDTRACK_SUFFIX = re.compile(r"(?<=[^\s._-])[\s._-]+2048[\s._-]+(?:stereo|surround)(?:[\s._-]+\d+kb(?:ps)?)?$", re.I)
_TMDB = re.compile(r"(?<![a-z0-9])tmdb(?:[\s:_=.\-]*(?:id)?)[\s:_=.\-]*(\d{1,10})", re.I)
_QUALITY_PATTERNS = {
    "resolution": (
        (r"4320p|8k", "4320p"),
        (r"2160p|4k|uhd|ultra[ ._-]?hd|3840\s*[x×]\s*2160", "2160p"),
        (r"1080p|fhd|full[ ._-]?hd|1920\s*[x×]\s*1080", "1080p"),
        (r"720p", "720p"),
        (r"480p", "480p"),
    ),
    "hdr": (
        (r"dolby[ ._-]*vision|dovi|dv", "dolby_vision"),
        (r"hdr10\+|hdr10plus", "hdr10_plus"),
        (r"hdr[ ._-]*vivid", "hdr_vivid"),
        (r"hdr10", "hdr10"),
        (r"hdr", "hdr"),
        (r"sdr", "sdr"),
    ),
    "video_codec": ((r"[hx][ ._-]*265|hevc", "hevc"), (r"[hx][ ._-]*264|avc", "avc"), (r"av1", "av1"), (r"vp9", "vp9")),
}
_CHANNEL_LAYOUT = r"[1-9]\.[0-2](?:\.[0-9])?"
_CHANNELS = rf"(?:{_CHANNEL_LAYOUT})?"
_FORMAT_PATTERNS = {
    "release_source": (
        (r"(?:bd)?remux", "remux"),
        (r"blu[ ._-]?ray", "bluray"),
        (r"web[ ._-]?dl", "web-dl"),
        (r"web[ ._-]?rip", "webrip"),
        (r"bdrip", "bdrip"),
        (r"hdtv", "hdtv"),
        (r"dvd(?:[ ._-]?rip)?", "dvd"),
        (r"hd[ ._-]?cam|camrip|telesync|telecine", "cam"),
    ),
    "audio_codec": (
        (r"(?:dolby[ ._-]?)?atmos", "atmos"),
        (rf"flac{_CHANNELS}", "flac"),
        (r"dts[ ._:-]?x", "dts-x"),
        (rf"true[ ._-]?hd{_CHANNELS}", "truehd"),
        (r"dts[ ._-]?hd", "dts-hd"),
        (rf"dts{_CHANNELS}", "dts"),
        (rf"(?:ddp|dd\+|e[ ._-]?ac[ ._-]?3|dolby[ ._-]?digital[ ._-]?(?:plus|\+)){_CHANNELS}", "eac3"),
        (rf"(?:ac[ ._-]?3|dd|dolby[ ._-]?digital){_CHANNELS}", "ac3"),
        (rf"aac{_CHANNELS}", "aac"),
        (r"mp3", "mp3"),
    ),
}
_AUDIO_TAG = "|".join(pattern for pattern, _ in _FORMAT_PATTERNS["audio_codec"])
_VIDEO_TAG = "|".join(pattern for pattern, _ in _QUALITY_PATTERNS["video_codec"])
_ENCODING_TAG = re.compile(rf"(?<![a-z0-9])(?:{_AUDIO_TAG}|{_VIDEO_TAG})(?:[ ._-]+(?:MA[ ._-]+)?{_CHANNEL_LAYOUT})?(?![a-z0-9])", re.I)
_ENCODING_COPY_SUFFIX = re.compile(rf"{_ENCODING_TAG.pattern}[ ._-]*\([1-9]\d{{0,2}}\)$", re.I)


def normalized_title(text: str) -> str:
    return "".join(character for character in unicodedata.normalize("NFKC", text).casefold() if character.isalnum())


def extension(name: str) -> str:
    return name.rpartition(".")[2].casefold() if "." in name else ""


def _quality(name: str, pattern_groups: dict) -> tuple[dict, list[int]]:
    result = {}
    starts = []
    for field, patterns in pattern_groups.items():
        for pattern, value in patterns:
            for match in re.finditer(rf"(?<![a-z0-9])(?:{pattern})(?![a-z0-9])", name, re.I):
                result.setdefault(field, value)
                starts.append(match.start())
    return result, starts


def _episode_numbers(parts: str) -> tuple[int, ...]:
    result = []
    for token in re.finditer(r"([-~]?)(?:e)?(\d+)", parts, re.I):
        number = int(token[2])
        if not number:
            return ()
        if token[1] and result:
            if not 0 <= number - result[-1] <= MAX_EPISODE_RANGE_DELTA:
                return ()
            result.extend(range(result[-1] + 1, number + 1))
        else:
            result.append(number)
    return tuple(result)


def _numeral(number: str) -> int:
    """An Arabic or Chinese number below one hundred, such as "12" or "十二"."""
    if number.isdecimal():
        return int(number)
    tens, ten, ones = number.partition("十")
    if ten:
        return 10 * (_CHINESE_DIGITS.index(tens) if tens else 1) + (_CHINESE_DIGITS.index(ones) if ones else 0)
    return _CHINESE_DIGITS.index(number)


def _season_number(parent: str) -> int | None:
    match = _SEASON.fullmatch(unicodedata.normalize("NFKC", parent).strip())
    return _numeral(match[1] or match[2]) if match else None


def _marked_episodes(stem: str) -> tuple[re.Match, tuple[int, ...]] | None:
    """The first episode marker other than SxxExx and the episodes it names; years and bare resolutions do not count."""
    for pattern in _MARKED_EPISODES:
        for match in pattern.finditer(stem):
            groups = match.groups()
            first = _numeral(groups[0])
            last = _numeral(groups[1]) if len(groups) > 1 and groups[1] else first
            if any(not number or number in _RESOLUTION_HEIGHTS or 1900 <= number <= 2099 for number in (first, last)):
                continue
            if first <= last <= first + MAX_EPISODE_RANGE_DELTA:
                return match, tuple(range(first, last + 1))
    return None


def season_folder_number(name: str) -> int | None:
    """The season a folder name such as "Season 1" or "第二季" stands for, or None."""
    return _season_number(name)


def tmdb_tags(text: str) -> tuple[int, ...]:
    """The non-zero TMDB ids tagged in a name, such as {tmdb-123}."""
    return tuple(sorted({int(tag[1]) for tag in _TMDB.finditer(unicodedata.normalize("NFKC", text)) if int(tag[1])}))


def _clean_title(value: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[._]+", " ", value)).strip(" []{}()_-.【】")


def _title_from(value: str, bounds: list[int]) -> str:
    head = value[: min(bounds, default=len(value))]
    title = _clean_title(head)
    # A release group in brackets often comes first, as in "[ANi] Show - 05"; keep the title when only one group is left.
    while (group := _LEADING_GROUP.match(head)) and (rest := _clean_title(head[group.end() :])):
        head, title = head[group.end() :], rest
    return title


def _release_year(value: str, marker: re.Match | None, date: re.Match | None, quality_starts: list[int]) -> re.Match | None:
    # The last year in the title section distinguishes a numeric title from its release year.
    selected = None
    quality_start = min(quality_starts, default=len(value))
    markers = tuple(_TMDB.finditer(value))
    for match in _YEAR.finditer(value, 0, date.start() if date else len(value)):
        if match.start() in quality_starts:
            continue
        if any(tag.start() <= match.start() < tag.end() for tag in markers):
            continue
        if selected and match.start() >= quality_start:
            break
        if normalized_title(value[: match.start()]):
            selected = match
    return selected


def _parent_title(parents: tuple[str, ...]) -> tuple[str, int | None]:
    for parent in reversed(parents):
        if _season_number(parent) is not None:
            continue
        parent = _WIDTH_SOUNDTRACK_SUFFIX.sub("", parent)
        marker, date = _TMDB.search(parent), _DATE.search(parent)
        year = _release_year(parent, marker, date, [])
        bounds = [match.start() for match in (marker, date, year) if match is not None]
        title = _title_from(parent, bounds)
        if title:
            return title, int(year[1]) if year else None
    return "", None


def parse_media_name(name: str, parent_names: tuple[str, ...] = ()) -> ParsedName:
    stem = name.rsplit(".", 1)[0] if extension(name) in VIDEO_EXTENSIONS | SUBTITLE_EXTENSIONS else name
    stem = _WIDTH_SOUNDTRACK_SUFFIX.sub("", unicodedata.normalize("NFKC", stem))
    quality, bounds = _quality(stem, _QUALITY_PATTERNS)
    parent_season = next((value for parent in reversed(parent_names) if (value := _season_number(parent)) is not None), None)
    ranges = list(_SEASON_EPISODES.finditer(stem))
    loose = _EPISODES.search(stem) if not ranges else None
    marked = _marked_episodes(stem) if not ranges and not loose else None
    named = _NAMED_SEASON.search(stem) if not ranges else None
    season = _numeral(named[1] or named[2]) if named else parent_season
    episodes = {(int(match[1]), number) for match in ranges for number in _episode_numbers(match[2])}
    if season is not None:
        episodes.update((season, number) for number in (_episode_numbers(loose[1]) if loose else marked[1] if marked else ()))
    if _CROSS_SEASON_RANGE.search(stem):
        episodes.clear()
    marker = _TMDB.search(stem)
    date = _DATE.search(stem)
    year = _release_year(stem, marker, date, bounds)
    identity_bounds = [match.start() for match in (*ranges, loose, marked[0] if marked else None, named, marker, date, year) if match is not None]
    # A title may contain a format name before the identifying year or episode.
    suffix = min(identity_bounds, default=0)
    formats, format_starts = _quality(stem[suffix:], _FORMAT_PATTERNS)
    quality.update(formats)
    bounds.extend(identity_bounds)
    bounds.extend(suffix + offset for offset in format_starts)
    title = _title_from(stem, bounds)
    parent_title, parent_year = _parent_title(parent_names)
    if not title:
        title = parent_title
    identities = tuple(sorted({int(tag[1]) for part in (stem, *parent_names) for tag in _TMDB.finditer(part) if int(tag[1])}))
    return ParsedName(
        title, int(year[1]) if year else parent_year, tuple(sorted(episodes)), quality, identities[0] if len(identities) == 1 else None, identities
    )


def has_explicit_episode_marker(stem: str) -> bool:
    return bool(_DATE.search(stem) or _EPISODES.search(stem) or _SEASON_EPISODES.search(stem) or _marked_episodes(stem))


def has_unmapped_episode(name: str, parsed: ParsedName) -> bool:
    if parsed.season_episodes:
        return False
    stem = unicodedata.normalize("NFKC", name.rsplit(".", 1)[0])
    if has_explicit_episode_marker(stem):
        return True
    if parsed.year is not None:
        for year in _YEAR.finditer(stem):
            if int(year[1]) == parsed.year and normalized_title(stem[: year.start()]) == normalized_title(parsed.title):
                stem = stem[year.end() :]
                # A copy counter after encoding metadata is not an absolute episode.
                stem = _ENCODING_COPY_SUFFIX.sub(" ", stem)
                break
    stem = _ENCODING_TAG.sub(" ", _TMDB.sub(" ", stem))
    return re.search(r"(?<![\da-z])\d{1,3}(?![\da-z])", stem, re.I) is not None
