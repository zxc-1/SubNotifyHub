"""剧集集号识别：扫描分组、结果物化与清理预览共用。

一整部剧共用一个 tmdb id，只按 media_id 分组会把不同的集当成同一作品的多个版本，
清理时把别的集移进回收站。这里从文件名（必要时从所在目录）认出季号和集号：

- SxxExx（S01E02 / s1e2 / S01.E02 / S01 E02），多集合一 S01E01-E02 / S01E01E02 / S01E01-02；1x02 / 01x02
- 第N集 / 第N话 / 第N話 / 第N期（N 可以是阿拉伯数字或中文数字），第01-02集，第N期上 / 中 / 下
- EPnn / Enn（前面不能紧贴字母，避免 WALL-E、REMUX 这类误判），EP01-02
- 按日期编号：20190504 / 2019-05-04 / 2019.5.4 / 2019年5月4日；「第N期」带日期时集号和日期都记
- 字幕组裸集号：「剧名 - 01 [1080p]」「[剧名][01][1080P]」，含 SP / OVA 前缀
- 季目录（Season 1 / S01 / 第二季 / Specials）里只有裸数字的文件：「01.mp4」「剧名 01.mkv」
- 季号：文件名里的 Sxx / Season x / 第x季，其次所在目录与上一层目录

认不出季号时用所在目录名区分（如「第一部 / 第二部」），同一集号在不同目录不当成同一集。
花絮、预告、SP、OVA 这类附加内容记成变体，和同号正片不是同一份内容。裸数字只在去掉分辨率、
编码、声道、年份和剧名里的数字后恰好剩一个候选时才认：宁可认不出，也不把两集认成同一集。
全角数字和字母先转成半角；小数集号（总集篇 12.5）不认，避免和第 12 集并成一组。

认不出集号的文件用 :func:`version_key` 判断是不是同一份内容的不同版本：季目录 / Specials 里、或直接放在
Extras / Trailers 这类目录里的文件比去掉剧名后剩下的文字；
文件名带番号的番号片只比光盘 / 分段号（CD2 / Part 2 / FC2 的 -2 / -B）和番号后面的分段词（SSIS-001-video1）；
其余比去掉剧名、技术参数、年份和番号后剩下的数字（Part 1 / CD2 / 裸集号），再加上花絮、预告、-trailer 这类标记；
数字紧贴字母的词也比：只剩这一个词时什么字母都算（Frieren01），旁边还有别的词时只算分段词、紧贴剧名的集号和补了零的编号。
键不同就不按 tmdb id / 番号合并，清理时也不当成保留文件的重复版本。
"""

from __future__ import annotations

import calendar
import re
import unicodedata
from dataclasses import dataclass, replace
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from core.media_identity import extract_code, is_av_style

_CN_NUMERALS = "零〇一二两三四五六七八九十百千"
_CN_DIGIT_VALUES = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNIT_VALUES = {"十": 10, "百": 100, "千": 1000}
_CN_NUMBER = r"\d{1,4}|[" + _CN_NUMERALS + r"]{1,6}"
# 多集合一的最后一集最多比第一集大这么多，超出的（S01E01-2023）当成年份等别的数字
_MAX_RANGE_SPAN = 100

# 集号后面紧跟「.5」这种小数（总集篇 12.5）不算集号；.1080p / .4K 后面还连着字母数字、.5.1 是声道，都不受影响
_NOT_DECIMAL = r"(?!\.\d(?![A-Za-z0-9]|\.\d))"
_SXXEXX_RE = re.compile(r"[Ss](\d{1,3})[\s._-]*[Ee](\d{1,4})(?!\d)" + _NOT_DECIMAL)
# 1x02 / 01x02；1920x1080、720x480 前后的位数对不上，x264 前面没有数字
_NXNN_RE = re.compile(r"(?<![A-Za-z0-9])(\d{1,2})[xX](\d{2,3})(?![A-Za-z0-9])" + _NOT_DECIMAL)
# 小数集号：S01E12.5 / EP12.5 / 1x12.5，整份文件当成认不出，弱规则也不再拿里面的数字当集号
_DECIMAL_EPISODE_RE = re.compile(
    r"(?:[Ss]\d{1,3}[\s._-]*[Ee]|(?<![A-Za-z])(?:EP[\s._-]*|E)|(?<![A-Za-z0-9])\d{1,2}[xX])\d{1,4}\.\d(?![A-Za-z0-9]|\.\d)",
    re.IGNORECASE,
)
# 「第一集团军」这类片名里的「集团」不是集号
_CN_EPISODE_RE = re.compile(r"第\s*(" + _CN_NUMBER + r")(?:\s*[-~至到]\s*(" + _CN_NUMBER + r"))?\s*([集话話期])(?!团)")
_EPISODE_RE = re.compile(r"(?<![A-Za-z])(?:EP[\s._-]*|E)(\d{1,4})(?![A-Za-z0-9])", re.IGNORECASE)
# DTS5.1 这类音轨标记前面紧贴字母，不能当成季号
_SEASON_RE = re.compile(r"(?<![A-Za-z0-9])(?:Season[\s._-]*|S)(\d{1,3})(?!\d)", re.IGNORECASE)
_CN_SEASON_RE = re.compile(r"第\s*(\d{1,3}|[" + _CN_NUMERALS + r"]{1,4})\s*季")
# 多集合一文件后半段：-E02 / E02 / -02 / .E10 / -S01E02 / .S01E02；后面紧跟字母或数字的（-1080p、-10bit）不算
_RANGE_TAIL_RE = re.compile(r"(?:[-~]|\.(?=[SsEe]\d)|(?=[Ee]\d))(?:[Ss](\d{1,3})[\s._-]*)?(?:[Ee][Pp]?)?(\d{1,4})(?:v\d+)?(?![A-Za-z0-9])")
# 第N期上 / 第N期(上) / 第N期（上集）/ 第N期 下半场；「上海站」「中国行」「下午茶」不是上下集
_PART_RE = re.compile(r"[\s._-]*(?:[(（【\[]\s*([上中下])\s*集?\s*[)）】\]]|([上中下])(?:集|半场|半部|篇)?(?![一-鿿]))")
# 中间隔着分辨率、日期时（第3期 1080p 上 / 第3期 20240503 下），前后都不贴着汉字的上 / 中 / 下也算：
# 认漏了上下集会把两半当成同一集的两个版本，宁可多拆一组
_LOOSE_PART_RE = re.compile(r"[(（【\[]\s*([上中下])\s*集?\s*[)）】\]]|(?<![一-鿿])([上中下])(?:集|半场|半部|篇)?(?![一-鿿])")
_AIR_DATE_SUFFIX_RE = re.compile(r"^\s*期")
_COMPACT_DATE_RE = re.compile(r"(?<!\d)(?P<year>(?:19|20)\d{2})(?P<month>0[1-9]|1[0-2])(?P<day>0[1-9]|[12]\d|3[01])(?!\d)")
_SEPARATED_DATE_RE = re.compile(r"(?<!\d)(?P<year>(?:19|20)\d{2})(?P<sep>[-._])(?P<month>1[0-2]|0?[1-9])(?P=sep)(?P<day>3[01]|[12]\d|0?[1-9])(?!\d)")
_CN_DATE_RE = re.compile(r"(?P<year>(?:19|20)\d{2})\s*年\s*(?P<month>\d{1,2})\s*月\s*(?P<day>\d{1,2})\s*[日号號]")
_AIR_DATE_PATTERNS = (_COMPACT_DATE_RE, _SEPARATED_DATE_RE, _CN_DATE_RE)

_VIDEO_EXT_RE = re.compile(r"\.(?:mkv|mp4|avi|ts|m2ts|rmvb|flv|wmv|mov|webm|iso|strm)(?:\.strm)?$", re.IGNORECASE)
# 字幕组的 CRC32 校验码（[A1B2C3D4]）：至少有一个字母，纯数字的（[20190504]）可能是日期
_CRC_RE = re.compile(r"[\[(](?=[0-9A-Fa-f]{0,7}[A-Fa-f])[0-9A-Fa-f]{8}[\])]")
# 字幕组裸集号「剧名 - 01 [1080p]」「剧名 - SP01」「剧名 - 12 END」
_DASH_NUMBER_RE = re.compile(r"(?<=\s)-\s+(?:(SP|OVA|OAD|ONA)\s*)?(\d{1,4})(?:v\d+)?(?:\s*END)?(?=\s|[\[(【（]|$)", re.IGNORECASE)
# 方括号裸集号「[剧名][01][1080P]」；分辨率都带 p，方括号里的裸 1080 是集号
_BRACKET_NUMBER_RE = re.compile(r"[\[【]\s*(?:(SP|OVA|OAD|ONA)\s*)?(\d{1,4})(?:v\d+)?(?:\s*END)?\s*[\]】]", re.IGNORECASE)
# 合集「- 01 ~ 12」不是单集
_BATCH_TAIL_RE = re.compile(r"\s*[~～]\s*\d")

_CJK_VARIANT_WORDS = "花絮|彩蛋|预告|預告|片花|加更|番外|特辑|特輯|特别篇|特別篇|幕后|幕後|纯享|純享|精华|精華|精编|会员|會員|先导"
_EN_VARIANT_WORDS = (
    r"SP|OVA|OAD|ONA|NCOP|NCED|Specials?|Extras?|Bonus|Menu|Preview|Trailer|Teaser|Sample|Featurette|Interview|Deleted"
    r"|Behind[\s._-]?the[\s._-]?Scenes"
)
_CJK_VARIANT_RE = re.compile("(" + _CJK_VARIANT_WORDS + ")")
_EN_VARIANT_RE = re.compile(r"(?<![A-Za-z])(" + _EN_VARIANT_WORDS + r")(?![A-Za-z])", re.IGNORECASE)
# 整个方括号就是附加内容标记：[OVA] / [SP] / [花絮]；[幕后之王] 这种剧名不算
_VARIANT_TAG_RE = re.compile(r"\s*(?:" + _CJK_VARIANT_WORDS + "|" + _EN_VARIANT_WORDS + r")\s*", re.IGNORECASE)
_VARIANT_ALIASES = {"預告": "预告", "特輯": "特辑", "特別篇": "特别篇", "幕後": "幕后", "純享": "纯享", "精華": "精华", "會員": "会员"}

_LEADING_TAG_RE = re.compile(r"^\s*[\[【][^\]】]*[\]】]")
_TAG_RE = re.compile(r"[\[【]([^\]】]*)[\]】]")
# 目录名里的年份、tmdb id、[tmdbid=…] 这类标签，比对剧名前去掉
_TITLE_TAG_RE = re.compile(r"[(\[{【（][^)\]}】）]*[)\]}】）]")
_TITLE_SPLIT_RE = re.compile(r"[\s._-]+")

_CN_SEASON = r"第\s*(?:\d{1,3}|[" + _CN_NUMERALS + r"]{1,4})\s*季"
# 季目录：Season 1 / S01 / 第二季，前面可带剧名，后面可带（年份）/ [标签]；Disc 1、Extras 不是
_SEASON_DIR_RE = re.compile(
    r"(?:.*?(?:[\s._-]|(?=第)))?(?:Season[\s._-]*\d{1,3}|S\d{1,3}|" + _CN_SEASON + r")"
    r"(?:[\s._-]*(?:\(\d{4}\)|（\d{4}）|\[[^\]]*\]|【[^】]*】))*",
    re.IGNORECASE,
)
_SPECIALS_DIR_RE = re.compile(r"(?:.*?[\s._-])?(?:Specials?|SPs?|特别篇|特別篇|番外篇?)", re.IGNORECASE)
# Emby / Jellyfin / Plex 的附加内容目录（整个目录名就是这个词）；里面的文件是花絮、预告，不是正片的版本
_EXTRAS_DIR_RE = re.compile(
    r"(?:Extras?|Featurettes?|Behind[\s._-]?the[\s._-]?Scenes|Deleted[\s._-]?Scenes|Interviews?|Scenes|Shorts|Trailers?|Samples?|Clips?|Others?|Backdrops|Bonus|"
    + _CJK_VARIANT_WORDS
    + r")",
    re.IGNORECASE,
)
# 裸数字之外的技术参数：分辨率、编码、位深、帧率、体积、码率、尺寸、声道（AAC2.0 / DDP5.1 / 7.1.4）
_TECH_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:\d{3,4}[pi]|[248]k|[xh]\.?26[45]|\d{1,2}-?bit|\d{2,3}(?:\.\d{1,3})?fps|\d+(?:\.\d+)?(?:gb|mb|mbps|kbps)|\d{3,4}x\d{3,4})"
    r"(?![A-Za-z0-9])|(?<!\d)(?<!\d\.)\d\.\d(?:\.\d)?(?!\d)|\d+帧",
    re.IGNORECASE,
)
_VERSION_RE = re.compile(r"(?<=\d)v\d{1,2}(?![A-Za-z0-9])", re.IGNORECASE)
_SEASON_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])(?:Season[\s._-]*\d{1,3}|S\d{1,3})(?![A-Za-z0-9])|" + _CN_SEASON, re.IGNORECASE)
_CJK_DIGIT_BOUNDARY_RE = re.compile(r"(?<=[一-鿿])(?=\d)|(?<=\d)(?=[一-鿿])")
_TOKEN_SPLIT_RE = re.compile(r"[\s._\[\]()【】（）{}]+")
# 版本键里的数字：前后不贴字母数字（SSIS-001、Frieren-01 里的数字算，AC3、x264、HDR10 不算）
_SIGNATURE_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9])(\d{1,4})(?![A-Za-z0-9])")
# 数字紧贴字母的词（video1 / v2 / Vol1 / Frieren01 / DVD1）：可能是分段号或集号，什么时候算见 _sequence_word
_SEQUENCE_WORD_RE = re.compile(r"([A-Za-z]+)(\d{1,3})")
# 紧贴字母的数字是技术参数时不算分段（HDR10 / AV1 / BIG5 / Rec709 / BD50 容量）；DVD5 / DVD9 也可能是盒装的第 5 / 9 张，照样算
_TECH_WORD_NUMBERS: dict[str, frozenset[int]] = {
    "hdr": frozenset({10}),
    "av": frozenset({1}),
    "vp": frozenset({8, 9}),
    "vc": frozenset({1}),
    "mpeg": frozenset({1, 2, 4}),
    "ac": frozenset({3, 4}),
    "eac": frozenset({3}),
    "hi": frozenset({10}),
    "main": frozenset({10}),
    "big": frozenset({5}),
    "bt": frozenset({601, 709}),
    "rec": frozenset({601, 709}),
    "bd": frozenset({25, 50, 66, 100}),
}
# 旁边还有别的词时只认这些分段词后面紧贴的编号（video1 中字 / SSIS-001-video1）；发布组名 GRP1、下载站 ygdy8 不在里面
_SEQUENCE_LETTERS = frozenset(
    {
        "video",
        "vid",
        "clip",
        "vol",
        "volume",
        "scene",
        "reel",
        "side",
        "file",
        "chapter",
        "episode",
        "ep",
        "pv",
        "cm",
        "op",
        "ed",
        "ncop",
        "nced",
        "trailer",
        "teaser",
        "dvd",
    }
)
_WORD_PIECE_SPLIT_RE = re.compile(r"[\W_]+")
# 文件名里的网址水印（www.sis001.com / @hhd800.com）：站名里的数字不是编号；主机名要带字母，1.cc 这种不算
_WEB_HOST_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:www\.)?[A-Za-z0-9]*[A-Za-z][A-Za-z0-9]*\.(?:com|net|org|cc|la|xyz|top|vip|info|club|cn)(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_NON_ALNUM_RE = re.compile(r"[^0-9a-z]+")
_NON_LETTER_RE = re.compile(r"[^a-z]+")
_DIGITS_RE = re.compile(r"\d+")
# 分段 / 光盘：Part 1、Pt.2、CD1、Disc 2（DVD5 / DVD9 分不清是容量还是第几张，这里不认；只剩这一个词时见 _sequence_word）
_DISC_PART_RE = re.compile(r"(?<![A-Za-z])(?:CD|Disc|Disk|Part|Pt)\s*(\d{1,2})(?![A-Za-z0-9])", re.IGNORECASE)
# 片名带数字的目录（Toy Story 3 (2010) / 玩具总动员3 {tmdb-10193}）：目录名要带年份或 tmdb / imdb 标签才算片名目录
_TITLE_FOLDER_RE = re.compile(r"\(\d{4}\)|（\d{4}）|\{(?:tmdb|imdb)[-_=]?\w+\}|\[(?:tmdb|imdb)id=\w+\]", re.IGNORECASE)
# 开头的字幕组标签 [Group]；纯数字的 [01] 是集号，不去
_LEADING_GROUP_TAG_RE = re.compile(r"^\s*[\[【](?=[^\]】]*[^\d\s\]】])[^\]】]*[\]】]")
# 文件名里的 {tmdb-550} / [tmdbid=550] / {imdb-tt0137523}：里面的数字不是版本号
_ID_TAG_RE = re.compile(r"[\[{](?:tmdb|imdb|tvdb)(?:id)?[-_=]?\w+[\]}]", re.IGNORECASE)
# Jellyfin / Plex 用文件名后缀标出的附加内容（Movie (2010)-trailer.mkv、-behindthescenes、-deletedscene），后面可带编号
_EXTRA_SUFFIX_RE = re.compile(
    r"(?:[\s._-](trailer|sample)|-(scene|clip|interview|behindthescenes|deletedscene|deleted|featurette|short|other|extra))(\d{0,2})$",
    re.IGNORECASE,
)
# FC2 的分段号 FC2-PPV-1234567-1 / _2；普通番号的 -1 已经算进番号本身（SSIS-001-1）
_FC2_PART_RE = re.compile(r"fc2[\s_-]*(?:ppv[\s_-]*)?\d{5,9}[\s_-]+(\d{1,2})(?![A-Za-z0-9])", re.IGNORECASE)
# 番号后面紧跟的单个字母分段 SSIS-001-A / ABP-123B；C（中字）、U（无码）是版本后缀，不算分段
_AV_LETTER_PART_RE = re.compile(r"[A-Za-z]{2,6}[\s_-]*\d{3,7}[\s_-]*([ABD-TV-Zabd-tv-z])(?![A-Za-z0-9])")
# 文件名里紧跟单个字母的番号（ABP-123A / ABP-123C）：extract_code 要求数字后是词边界，认不出这种写法
_GLUED_CODE_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{2,6})[\s_-]+(\d{3,7})[A-Za-z](?![A-Za-z0-9])")


@dataclass(frozen=True, slots=True)
class EpisodeIdentity:
    """一集的身份：集号或播出日期 + 季号；季号认不出时记下所在目录，用来区分同号的不同分季目录。

    last_episode 是多集合一文件的最后一集，part 是「第N期上 / 中 / 下」，variant 是花絮、SP、OVA
    这类附加内容；三者任意一个不同，都不是同一份内容。
    """

    episode: int | None = None
    season: int | None = None
    scope: str = ""
    last_episode: int | None = None
    air_date: str | None = None
    part: str = ""
    variant: str = ""

    def __post_init__(self) -> None:
        if self.episode is None and self.air_date is None:
            raise ValueError("EpisodeIdentity 需要集号或播出日期")

    @property
    def marker(self) -> str:
        """单集的 SxxExx 标记；季号认不出、多集合一、按日期、上下集、附加内容时为空。"""
        if self.season is None or self.episode is None or self.last_episode is not None or self.air_date is not None:
            return ""
        if self.part or self.variant:
            return ""
        return f"S{self.season:02d}E{self.episode:02d}"

    @property
    def group_key(self) -> str:
        """分组键：键相同才可能是同一集的不同版本。"""
        label = self._label()
        return label if self.season is not None else f"{label}@{self.scope}"

    def _label(self) -> str:
        label = f"S{self.season:02d}" if self.season is not None else ""
        if self.episode is not None:
            label += f"E{self.episode:02d}"
        if self.last_episode is not None:
            label += f"-E{self.last_episode:02d}"
        if self.air_date is not None:
            label += f"{'.' if self.episode is not None else ''}D{self.air_date}"
        if self.part:
            label += f"-{self.part}"
        if self.variant:
            label += f"#{self.variant}"
        return label

    def differs_from(self, other: EpisodeIdentity) -> bool:
        """能断定是另一集：两边都认得出的季号 / 集号 / 日期不同，或者多集范围、上下集、附加内容不同。"""
        for mine, theirs in ((self.season, other.season), (self.episode, other.episode), (self.air_date, other.air_date)):
            if mine is not None and theirs is not None and mine != theirs:
                return True
        return (self.last_episode, self.part, self.variant) != (other.last_episode, other.part, other.variant)


def parse_episode_identity(path: str, name: str = "") -> EpisodeIdentity | None:
    """从路径认出集号，路径认不出时再看文件名；都认不出（电影、没有集号的花絮）返回 None。"""
    identity = _identity_from_segments(_segments(path))
    if identity is None and name and name != path:
        identity = _identity_from_segments(_segments(name))
    return identity


def file_episode_identity(file_obj: Any) -> EpisodeIdentity | None:
    """文件的集号：优先本地 .strm 路径（带季目录），其次文件自己的路径 / 文件名。"""
    strm_path = _strm_path(getattr(file_obj, "provenance", None))
    if strm_path:
        identity = parse_episode_identity(strm_path)
        if identity is not None:
            return identity
    return parse_episode_identity(str(getattr(file_obj, "path", "") or ""), str(getattr(file_obj, "name", "") or ""))


def episode_group_key(file_obj: Any) -> str:
    """文件的分组键；不是剧集时为空串。"""
    identity = file_episode_identity(file_obj)
    return identity.group_key if identity is not None else ""


def version_key(file_obj: Any) -> str:
    """同一个 tmdb id / 番号下，两份文件的键相同才可能是同一份内容的不同版本。

    认得出集号时就是 :attr:`EpisodeIdentity.group_key`。认不出集号时：番号片按番号判重，只区分光盘 / 分段和番号后面的分段词；
    季目录 / Specials 里、或直接放在 Extras 这类目录里的文件比去掉剧名、技术参数和年份后剩下的文字（花絮和预告不是同一份）；
    其余比剩下的数字（Part 1 / CD2 / 没有季目录的「剧名 01」）、数字紧贴字母的分段词或集号（video1 / Show01）和花絮、-trailer 这类标记，
    都不剩时键为空，电影的不同版本照旧合并。
    """
    identity = file_episode_identity(file_obj)
    if identity is not None:
        return identity.group_key
    segments = _version_segments(file_obj)
    if not segments:
        return ""
    file_index = len(segments) - 1
    containers = segments[max(0, file_index - 2) : file_index][::-1]
    stem = _ID_TAG_RE.sub(" ", _clean_stem(segments[file_index]))
    if is_av_style("/".join(segments), segments[-1]) and _stem_code(stem):
        return _part_signature(stem)
    if _in_structure_dir(containers):
        return _residual_key(stem, containers)
    return _number_signature(stem, containers, _media_code(file_obj))


def _version_segments(file_obj: Any) -> list[str]:
    """优先本地 .strm 路径（有真实目录），其次文件自己的路径 / 文件名。"""
    for value in (_strm_path(getattr(file_obj, "provenance", None)), getattr(file_obj, "path", ""), getattr(file_obj, "name", "")):
        segments = _segments(str(value or ""))
        if segments:
            return segments
    return []


def _in_structure_dir(containers: list[str]) -> bool:
    """季目录（中间可隔一层 Disc 1）、Specials，或文件直接放在 Extras / Trailers 这类目录里：认不出集号的文件多半是
    不同的集或花絮。附加内容目录只看文件所在的那一层，分类目录叫 Other 的电影照旧按版本合并。"""
    if any(_season_dir(folder) is not None for folder in containers):
        return True
    return bool(containers) and bool(_EXTRAS_DIR_RE.fullmatch(" ".join(containers[0].split())))


def _media_code(file_obj: Any) -> str:
    """文件的番号：media_id 是 code: 开头时就是它，没有 media_id 时和扫描分组一样按路径认。同一组文件番号相同。"""
    media_id = str(getattr(file_obj, "media_id", "") or "")
    if media_id.startswith("code:"):
        return media_id[len("code:") :].split("|", 1)[0]
    if media_id:
        return ""
    return extract_code(str(getattr(file_obj, "path", "") or ""))


def _stem_code(stem: str) -> str:
    """文件名本身带的番号；番号写在目录名里、文件名只有 1.mp4 / video.mp4 时为空。"""
    code = extract_code("", stem)
    if code:
        return code
    match = _GLUED_CODE_RE.search(stem)
    return f"{match.group(1).upper()}-{match.group(2)}" if match else ""


def _part_signature(stem: str) -> str:
    """番号片按番号判重：只区分光盘 / 分段（CD1 / Part 2 / FC2-PPV-1234567-2 / SSIS-001-B）和番号后面的分段词（SSIS-001-video1），
    中字 -C、无码 -U、4K 这类后缀照旧当成版本。番号前面的内容（hhd800.com@ 这类站点前缀）不看。"""
    numbers = sorted({int(number) for number in (*_DISC_PART_RE.findall(stem), *_FC2_PART_RE.findall(stem))})
    parts = [f"p{number}" for number in numbers] + sorted({f"p{letter.lower()}" for letter in _AV_LETTER_PART_RE.findall(stem)})
    parts += _code_tail_marks(stem, _stem_code(stem))
    return "#" + ".".join(parts) if parts else ""


def _residual_key(stem: str, containers: list[str]) -> str:
    """去掉字幕组、剧名、技术参数和年份后剩下的文字，加上所在目录（同名花絮不跨季）。"""
    tokens = _drop_title(_bare_tokens(_LEADING_GROUP_TAG_RE.sub(" ", stem, count=1)), containers)
    rest = " ".join(token.lower() for token in tokens if not _is_year(token))
    scope = "/".join(" ".join(folder.split()).lower() for folder in containers)
    return f"?{scope}:{rest}"


def _number_signature(stem: str, containers: list[str], code: str) -> str:
    """去掉字幕组、剧名、技术参数、年份后剩下的数字，加上花絮 / -trailer 这类标记；目录名里片名带的数字
    （Toy Story 3）不算。文件名带着这一组的番号时（番号片放在 /av/ 之外），番号里的数字不算，-B 这类分段算。
    数字紧贴字母的词（video1 / Vol2 / Show01）也算，见 :func:`_sequence_word`；文件名带着这一组的番号时只看番号后面的，
    见 :func:`_code_tail_marks`。"""
    own_code = code if code and _stem_code(stem) == code else ""
    excluded = {int(number) for number in _SIGNATURE_NUMBER_RE.findall(own_code)}
    excluded.update(
        int(number) for folder in containers if _TITLE_FOLDER_RE.search(folder) for number in _SIGNATURE_NUMBER_RE.findall(_TITLE_TAG_RE.sub(" ", folder))
    )
    text = " ".join(_drop_title(_bare_tokens(_WEB_HOST_RE.sub(" ", _LEADING_GROUP_TAG_RE.sub(" ", stem, count=1))), containers))
    parts = [f"p{int(number)}" for number in _DISC_PART_RE.findall(text)]
    if own_code:
        parts += sorted({f"p{letter.lower()}" for letter in _AV_LETTER_PART_RE.findall(stem)})
    rest = _DISC_PART_RE.sub(" ", text)
    leftover = _SIGNATURE_NUMBER_RE.findall(rest)
    numbers = [str(int(number)) for number in leftover if not _is_year(number) and int(number) not in excluded]
    marks = set(_sequence_word(rest, containers, code, scan_neighbours=not own_code))
    if own_code:
        marks.update(_code_tail_marks(stem, own_code))
    signature = ".".join([*parts, *numbers, *sorted(marks)])
    labels = _extra_labels(text, stem)
    if labels:
        signature = f"{signature}~{'+'.join(labels)}"
    return f"#{signature}" if signature else ""


def _sequence_word(rest: str, containers: list[str], code: str, *, scan_neighbours: bool = True) -> list[str]:
    """去掉片名、技术参数和年份后数字紧贴字母的词（video1 / v2 / Vol1 / Frieren01 / DVD1）：这个词就是分段号或集号。

    这种数字前面贴着字母，上面按数字比的时候看不到，video1 和 video2 的键会一样。整段只剩这一个词时什么字母都算；
    旁边还有别的词（video1 中字 / Show01.x264-GRP）或用连字符连着别的词时（Movie-video1）只算分段词、紧贴剧名的集号和补了零的编号，
    见 :func:`_neighbour_marks`。技术参数（HDR10 / BIG5 / BD50）和这一组的番号、目录名本身（SSIS001 / ToyStory3）都不算。
    键里带 @，和原来的键都不一样：只会把原来并在一起的文件拆开，不会把原来分开的并到一起。
    """
    words = [token for token in rest.split() if any(char.isalnum() for char in token) and not _is_year(token)]
    excluded = _excluded_keys(code, containers)
    match = _SEQUENCE_WORD_RE.fullmatch(words[0]) if len(words) == 1 else None
    if match is None:
        return _neighbour_marks(words, containers, excluded) if scan_neighbours else []
    key = _glued_key(match.group(1), match.group(2), excluded)
    return [f"@{key}"] if key else []


def _neighbour_marks(words: list[str], containers: list[str], excluded: set[str]) -> list[str]:
    """好几个词里挑出分段词（video / clip / Vol…）、紧贴剧名的集号（Show01）和补了零的编号（Kimetsunoyaiba01）。

    发布组名 GRP1、下载站水印 ygdy8 这类字母不认识、数字也没补零的词不算。番号片不走这里：番号前面的站点前缀
    （sis001.com@）会被当成补了零的编号，番号片只看番号后面的，见 :func:`_code_tail_marks`。
    """
    titles = {_NON_LETTER_RE.sub("", _TITLE_TAG_RE.sub(" ", folder).lower()) for folder in containers} - {""}
    marks = {
        f"@{key}"
        for letters, digits in _glued_pieces(" ".join(words))
        if letters in _SEQUENCE_LETTERS or letters in titles or _zero_padded(digits)
        if (key := _glued_key(letters, digits, excluded))
    }
    return sorted(marks)


def _code_tail_marks(stem: str, code: str) -> list[str]:
    """文件名里番号后面紧跟的分段词（SSIS-001-video1 / ABF-123 clip02）；光盘号先去掉（CD01 已经算成 p1）。

    只看番号第一次出现之后：番号前面常是 hhd800.com@ 这类站点前缀，同一部片子带不带前缀不能拆开。
    """
    end = _code_end(stem, code)
    if end is None:
        return []
    tail = _CJK_DIGIT_BOUNDARY_RE.sub(" ", _DISC_PART_RE.sub(" ", _WEB_HOST_RE.sub(" ", stem[end:])))
    excluded = {_alnum_key(code)}
    marks = {
        f"@{key}"
        for letters, digits in _glued_pieces(tail)
        if letters in _SEQUENCE_LETTERS or _zero_padded(digits)
        if (key := _glued_key(letters, digits, excluded))
    }
    return sorted(marks)


def _code_end(stem: str, code: str) -> int | None:
    """番号在文件名里第一次出现的结尾位置；写法不同（SSIS-001 / ssis_1 / FC2-PPV-1234567）都认，找不到时为 None。"""
    prefix, _, rest = code.partition("-")
    number = rest.split("-", 1)[0]
    if not prefix or not number.isdigit():
        return None
    pattern = re.compile(rf"(?<![A-Za-z0-9]){re.escape(prefix)}[\s_-]*(?:ppv[\s_-]*)?0*{int(number)}(?!\d)", re.IGNORECASE)
    match = pattern.search(stem)
    return match.end() if match else None


def _glued_pieces(text: str) -> list[tuple[str, str]]:
    """把文字按非字母数字切开，挑出整段就是「字母 + 数字」的片段（video1 / Show01），字母转小写。"""
    pieces = []
    for piece in _WORD_PIECE_SPLIT_RE.split(text):
        match = _SEQUENCE_WORD_RE.fullmatch(piece)
        if match:
            pieces.append((match.group(1).lower(), match.group(2)))
    return pieces


def _glued_key(letters: str, digits: str, excluded: set[str]) -> str:
    """紧贴字母的编号的键（video01 → video1）；技术参数（HDR10 / AV1）或番号、目录名本身时为空。"""
    letters, number = letters.lower(), int(digits)
    if number in _TECH_WORD_NUMBERS.get(letters, frozenset()):
        return ""
    key = f"{letters}{number}"
    return "" if key in excluded else key


def _excluded_keys(code: str, containers: list[str]) -> set[str]:
    """这一组的番号和目录名本身（SSIS001 / ToyStory3），比 :func:`_alnum_key`。"""
    return {_alnum_key(code), *(_alnum_key(_TITLE_TAG_RE.sub(" ", folder)) for folder in containers)}


def _zero_padded(digits: str) -> bool:
    return len(digits) > 1 and digits.startswith("0")


def _alnum_key(text: str) -> str:
    """只留小写字母和数字、数字去掉前导零：SSIS-001 / ssis001 / SSIS 1 都是 ssis1，Toy Story 3 是 toystory3。"""
    return _DIGITS_RE.sub(lambda match: str(int(match.group())), _NON_ALNUM_RE.sub("", text.lower()))


def _extra_labels(text: str, stem: str) -> list[str]:
    """去掉片名后剩下的花絮 / 预告 / Sample，和文件名末尾的 -trailer2、-behindthescenes 这类后缀（带编号时编号也算）。"""
    labels = {_normalize_variant(label) for label in _variant_matches(text)}
    suffix = _EXTRA_SUFFIX_RE.search(stem.rstrip())
    if suffix:
        labels.add(f"{(suffix.group(1) or suffix.group(2)).lower()}{suffix.group(3)}")
    return sorted(labels)


def _strm_path(provenance: Any) -> str:
    if isinstance(provenance, dict):
        return str(provenance.get("strm_path") or "")
    return str(getattr(provenance, "strm_path", "") or "")


def _segments(value: str) -> list[str]:
    raw = str(value or "").strip()
    if "://" in raw:
        raw = _path_from_url(raw)
    # 全角数字 / 字母 / 括号转半角（Ｓ０１Ｅ０２ → S01E02）；先切目录再转，全角斜杠不会多切出一层
    return [unicodedata.normalize("NFKC", segment) for segment in re.split(r"[\\/]", raw) if segment.strip()]


def _path_from_url(url: str) -> str:
    """MediaHelp 代理 URL 的真实文件名在 fileName= 里；其余 URL 取解码后的路径部分。"""
    try:
        split = urlsplit(url)
        file_name = parse_qs(split.query).get("fileName", [""])[0]
    except ValueError:
        return ""
    return file_name or unquote(split.path)


def _identity_from_segments(segments: list[str]) -> EpisodeIdentity | None:
    # 集号优先认文件名；文件名没有时（一集一个目录，如 Show.S01E02/video.mkv）认所在目录名，
    # 目录名只认 SxxExx / 第N集 / EPnn 这类明确写出集号的写法。
    if not segments:
        return None
    file_index = len(segments) - 1
    containers = segments[max(0, file_index - 2) : file_index][::-1]
    identity = _file_identity(_clean_stem(segments[file_index]), containers)
    if identity is not None:
        return _with_context(identity, containers)
    if file_index < 1:
        return None
    folder_containers = segments[max(0, file_index - 3) : file_index - 1][::-1]
    identity = _strong_identity(segments[file_index - 1], folder_containers)
    return _with_context(identity, folder_containers) if identity is not None else None


def _with_context(identity: EpisodeIdentity, containers: list[str]) -> EpisodeIdentity:
    # 季号优先认文件名，其次往上两层目录（Season 1/、Season 1/Disc 1/）
    if identity.season is not None:
        return identity
    for folder in containers:
        season = _season(folder)
        if season is not None:
            return replace(identity, season=season)
    scope = containers[0] if containers else ""
    return replace(identity, scope=" ".join(scope.split()).lower())


def _clean_stem(segment: str) -> str:
    """去掉视频扩展名（含 .mkv.strm）和字幕组 CRC32 校验码。"""
    return _CRC_RE.sub(" ", _VIDEO_EXT_RE.sub("", segment))


def _file_identity(stem: str, containers: list[str]) -> EpisodeIdentity | None:
    # 字幕组裸集号排在日期前面：番剧文件名里带的首播日期不能顶掉集号（同一天连播两集）
    if _DECIMAL_EPISODE_RE.search(stem):
        return None
    return (
        _strong_identity(stem, containers)
        or _dash_identity(stem, containers)
        or _bracket_identity(stem, containers)
        or _air_date_identity(stem, containers)
        or _season_dir_identity(stem, containers)
    )


def _strong_identity(text: str, containers: list[str]) -> EpisodeIdentity | None:
    """明确写出集号的写法：SxxExx、1x02、第N集 / 话 / 期、EPnn；这几种不认附加内容标记。"""
    if _DECIMAL_EPISODE_RE.search(text):
        return None
    match = _SXXEXX_RE.search(text)
    if match:
        season, episode = int(match.group(1)), int(match.group(2))
        return EpisodeIdentity(episode=episode, season=season, last_episode=_range_end(text, match.end(), episode, season))
    match = _NXNN_RE.search(text)
    if match:
        return EpisodeIdentity(episode=int(match.group(2)), season=int(match.group(1)))
    return _cn_identity(text, containers) or _ep_identity(text)


def _range_end(text: str, pos: int, first: int, season: int | None) -> int | None:
    """多集合一的最后一集：E01-E02 / E01E02 / E01-02 / E01.S01E02；每一集要比前一集大，跨度不超过上限。"""
    last: int | None = None
    previous = first
    while True:
        match = _RANGE_TAIL_RE.match(text, pos)
        if match is None:
            return last
        tail_season = match.group(1)
        number = int(match.group(2))
        if (tail_season is not None and int(tail_season) != season) or not previous < number <= first + _MAX_RANGE_SPAN:
            return last
        last = previous = number
        pos = match.end()


def _cn_identity(text: str, containers: list[str]) -> EpisodeIdentity | None:
    match = _CN_EPISODE_RE.search(text)
    if match is None:
        return None
    episode = _number(match.group(1))
    if episode is None:
        return None
    tail = text[match.end() :]
    # 「第N期」常和播出日期一起出现：第3期 20240503 和第3期 20240504 是两期
    air_date = _find_air_date(text)[0] if match.group(3) == "期" else None
    return EpisodeIdentity(
        episode=episode,
        season=_season(text),
        last_episode=_cn_range_end(episode, match.group(2)),
        air_date=air_date,
        part=_part(tail),
        variant=_variant_label([*_head_labels(text[: match.start()], containers), *_variant_matches(tail)]),
    )


def _cn_range_end(first: int, token: str | None) -> int | None:
    last = _number(token) if token else None
    if last is None or not first < last <= first + _MAX_RANGE_SPAN:
        return None
    return last


def _ep_identity(text: str) -> EpisodeIdentity | None:
    match = _EPISODE_RE.search(text)
    if match is None:
        return None
    episode = int(match.group(1))
    season = _season(text)
    return EpisodeIdentity(episode=episode, season=season, last_episode=_range_end(text, match.end(), episode, season))


def _air_date_identity(stem: str, containers: list[str]) -> EpisodeIdentity | None:
    """按日期编号的综艺：快乐大本营 20190504 / 2019-05-04 / 2019年5月4日，后面可带「期」和上下集。"""
    air_date, match = _find_air_date(stem)
    if air_date is None or match is None:
        return None
    tail = _AIR_DATE_SUFFIX_RE.sub("", stem[match.end() :], count=1)
    return EpisodeIdentity(
        air_date=air_date,
        season=_season(stem),
        part=_part(tail),
        variant=_variant_label([*_head_labels(stem[: match.start()], containers), *_variant_matches(tail)]),
    )


def _find_air_date(text: str) -> tuple[str | None, re.Match[str] | None]:
    for pattern in _AIR_DATE_PATTERNS:
        for match in pattern.finditer(text):
            air_date = _valid_date(match)
            if air_date:
                return air_date, match
    return None, None


def _valid_date(match: re.Match[str]) -> str:
    """真实存在的日期才算（20191304、2019-02-31 不算），统一成 YYYY-MM-DD。"""
    year, month, day = int(match.group("year")), int(match.group("month")), int(match.group("day"))
    if not 1 <= month <= 12 or not 1 <= day <= calendar.monthrange(year, month)[1]:
        return ""
    return f"{year:04d}-{month:02d}-{day:02d}"


def _dash_identity(stem: str, containers: list[str]) -> EpisodeIdentity | None:
    """字幕组裸集号：「剧名 - 01 [1080p]」「剧名 - SP01」「剧名 - 12 END」；合集「- 01 ~ 12」不认。"""
    matches = list(_DASH_NUMBER_RE.finditer(stem))
    if any(_BATCH_TAIL_RE.match(stem, match.end()) for match in matches):
        return None
    return _bare_identity(stem, [match for match in matches if _plausible_bare(match)], containers)


def _bracket_identity(stem: str, containers: list[str]) -> EpisodeIdentity | None:
    """方括号裸集号：「[剧名][01][1080P]」；最前面的方括号是字幕组或合集序号，不算。"""
    matches = [match for match in _BRACKET_NUMBER_RE.finditer(stem) if stem[: match.start()].strip() and _plausible_bare(match)]
    return _bare_identity(stem, matches, containers)


def _plausible_bare(match: re.Match[str]) -> bool:
    """年份不是集号；没有 SP / OVA 前缀的一位数（Avengers - 4）多半是片名的一部分。"""
    number = match.group(2)
    return not _is_year(number) and (bool(match.group(1)) or len(number) >= 2)


def _bare_identity(stem: str, matches: list[re.Match[str]], containers: list[str]) -> EpisodeIdentity | None:
    """恰好一个候选（同一集号重复出现算一个）才认；两个以上不同候选时宁可认不出。"""
    candidates = {(int(match.group(2)), (match.group(1) or "").upper()) for match in matches}
    if len(candidates) != 1:
        return None
    match = matches[0]
    labels = [match.group(1) or "", *_head_labels(stem[: match.start()], containers), *_variant_matches(stem[match.end() :])]
    return EpisodeIdentity(episode=int(match.group(2)), season=_season(stem), variant=_variant_label(labels))


def _head_labels(head: str, containers: list[str]) -> list[str]:
    """集号前面的附加内容标记：[OVA] 这种整个方括号，或去掉剧名后剩下的 OVA / 花絮；字幕组和剧名里的关键字不算。"""
    head = _LEADING_TAG_RE.sub("", head, count=1)
    labels = [tag for tag in _TAG_RE.findall(head) if _VARIANT_TAG_RE.fullmatch(tag)]
    plain = _normalized_title(_TAG_RE.sub(" ", head))
    for folder in containers:
        title = _normalized_title(_TITLE_TAG_RE.sub(" ", folder))
        if title and plain.startswith(title):
            plain = plain[len(title) :]
            break
    return labels + _variant_matches(plain)


def _normalized_title(text: str) -> str:
    return " ".join(part for part in _TITLE_SPLIT_RE.split(text.lower()) if part)


def _variant_matches(text: str) -> list[str]:
    return [*_CJK_VARIANT_RE.findall(text), *_EN_VARIANT_RE.findall(text)]


def _variant_label(labels: list[str]) -> str:
    """附加内容标签：统一大小写、繁简和单复数后去重排序，用 + 连起来。"""
    return "+".join(sorted({_normalize_variant(label) for label in labels if label.strip()}))


def _normalize_variant(label: str) -> str:
    text = re.sub(r"[\s._-]+", "", label).lower()
    text = _VARIANT_ALIASES.get(text, text)
    return text[:-1] if text in {"specials", "extras"} else text


def _season_dir_identity(stem: str, containers: list[str]) -> EpisodeIdentity | None:
    """季目录里只有裸数字的文件：「Season 1/01.mp4」「第二季/庆余年 03.mkv」；去掉剧名后要恰好剩一个数字。"""
    dir_season = _season_dir(containers[0]) if containers else None
    if dir_season is None:
        return None
    tokens = _drop_title(_bare_tokens(stem), containers)
    numbers = [index for index, token in enumerate(tokens) if _is_bare_number(token)]
    if len(numbers) != 1:
        return None
    index = numbers[0]
    stem_season = _season(stem)
    rest = " ".join(tokens[:index] + tokens[index + 1 :])
    return EpisodeIdentity(
        episode=int(tokens[index]),
        season=stem_season if stem_season is not None else dir_season,
        variant=_variant_label(_variant_matches(rest)),
    )


def _season_dir(folder: str) -> int | None:
    """季目录的季号：Season 1 / S01 / 第二季 / 剧名 第二季；Specials / SP 是第 0 季。"""
    name = " ".join(folder.split())
    if _SPECIALS_DIR_RE.fullmatch(name):
        return 0
    if not _SEASON_DIR_RE.fullmatch(name):
        return None
    return _season(name)


def _drop_title(tokens: list[str], containers: list[str]) -> list[str]:
    """剧名本身是数字（24、1883）时先去掉剧名再数：比对上一层剧目录名，其次季目录名里季号前面的部分。"""
    lowered = [token.lower() for token in tokens]
    for folder in (*containers[1:2], *containers[:1]):
        title = [token.lower() for token in _bare_tokens(_TITLE_TAG_RE.sub(" ", folder))]
        if title and lowered[: len(title)] == title:
            return tokens[len(title) :]
    return tokens


def _bare_tokens(text: str) -> list[str]:
    """去掉技术参数、版本号和季号后切成词，中文和数字之间也切开（庆余年03 → 庆余年 03）。"""
    text = _SEASON_TOKEN_RE.sub(" ", _VERSION_RE.sub("", _TECH_RE.sub(" ", text)))
    return [token for token in _TOKEN_SPLIT_RE.split(_CJK_DIGIT_BOUNDARY_RE.sub(" ", text)) if token]


def _is_bare_number(token: str) -> bool:
    return token.isascii() and token.isdigit() and len(token) <= 4 and not _is_year(token)


def _is_year(token: str) -> bool:
    return len(token) == 4 and token[:2] in {"19", "20"}


def _part(text: str) -> str:
    match = _PART_RE.match(text) or _LOOSE_PART_RE.search(text)
    return (match.group(1) or match.group(2)) if match else ""


def _season(text: str) -> int | None:
    match = _SEASON_RE.search(text)
    if match:
        return int(match.group(1))
    match = _CN_SEASON_RE.search(text)
    return _number(match.group(1)) if match else None


def _number(token: str) -> int | None:
    if token.isdecimal():
        return int(token)
    return _cn_number(token)


def _cn_number(token: str) -> int | None:
    """中文数字转整数：一 / 十二 / 二十三 / 一百零五。"""
    total = 0
    digit = 0
    for char in token:
        if char in _CN_DIGIT_VALUES:
            digit = _CN_DIGIT_VALUES[char]
        elif char in _CN_UNIT_VALUES:
            total += (digit or 1) * _CN_UNIT_VALUES[char]
            digit = 0
        else:
            return None
    return (total + digit) or None


__all__ = ["EpisodeIdentity", "episode_group_key", "file_episode_identity", "parse_episode_identity", "version_key"]
