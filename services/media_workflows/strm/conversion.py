"""URL conversion and directory-scoped filesystem operations for existing STRM files."""

import os
import re
import stat
from contextlib import suppress
from hashlib import sha256
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.strm.access import preserve_access, remove_staging_directory, staging_directory
from services.media_workflows.strm.paths import output_parent, safe_output_root

_MAX_BYTES = 16384
_MAX_FILES = 5000
_BOM = b"\xef\xbb\xbf"
_WHITESPACE = " \t\r\n"


def _split_url(url):
    if any(character.isspace() or ord(character) < 32 or ord(character) == 127 for character in url):
        raise MediaWorkflowError("VALIDATION_ERROR", "STRM 必须包含单行 HTTP 或 HTTPS URL")
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError
        _ = parsed.port
    except ValueError:
        raise MediaWorkflowError("VALIDATION_ERROR", "STRM URL 格式无效") from None
    return parsed


def _query(parsed):
    params = {}
    for key, value in parse_qsl(parsed.query, keep_blank_values=True):
        params.setdefault(key, value)
    return params


def url_parameters(url: str) -> dict[str, str]:
    return _query(_split_url(url))


def convert_url(url: str, mappings=(), replacement=None) -> str:
    parsed = _split_url(url)
    params = _query(parsed)
    for mapping in mappings:
        old, new = mapping["old_name"], mapping["new_name"]
        if not old or not new:
            raise MediaWorkflowError("VALIDATION_ERROR", "参数名不能为空")
        default = mapping.get("default_value")
        value = default if mapping.get("force_override") and default is not None else params.get(new, params.get(old, default))
        if old != new:
            params.pop(old, None)
        if value is not None:
            params[new] = value
    replacement = replacement or {}
    scheme = replacement.get("protocol") or parsed.scheme
    path = replacement.get("path") or parsed.path
    host = replacement.get("host")
    port = replacement.get("port")
    if path and (not path.startswith("/") or any(character in path for character in "?#")):
        raise MediaWorkflowError("VALIDATION_ERROR", "STRM 替换路径必须以 / 开头")
    netloc = parsed.netloc
    if host or port:
        if host and re.search(r"[/\\?#@]", host):
            raise MediaWorkflowError("VALIDATION_ERROR", "STRM 替换主机格式无效")
        hostname = (host or parsed.hostname).strip("[]")
        address = f"[{hostname}]" if ":" in hostname else hostname
        if port and (not re.fullmatch(r"[0-9]{1,5}", port) or not 1 <= int(port) <= 65535):
            raise MediaWorkflowError("VALIDATION_ERROR", "STRM 替换端口无效")
        port = port or parsed.port
        credentials = parsed.netloc.rsplit("@", 1)[0] + "@" if "@" in parsed.netloc else ""
        netloc = credentials + address + (f":{port}" if port is not None else "")
    converted = urlunsplit((scheme, netloc, path, urlencode(params), ""))
    _split_url(converted)
    return converted


def _readable_url(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig").strip(_WHITESPACE)
    except UnicodeError:
        raise MediaWorkflowError("VALIDATION_ERROR", "STRM 内容必须使用 UTF-8") from None


def convert_content(data: bytes, mappings, replacement) -> bytes:
    source = _readable_url(data)
    converted = convert_url(source, mappings, replacement)
    content = data.decode("utf-8-sig")
    start = len(content) - len(content.lstrip(_WHITESPACE))
    end = len(content.rstrip(_WHITESPACE))
    result = (content[:start] + converted + content[end:]).encode()
    return (_BOM if data.startswith(_BOM) else b"") + result


def _identity(info):
    return [info.st_dev, info.st_ino]


def directory(root: Path, roots):
    safe_output_root(root, roots)
    return output_parent(root, "browse", roots)


def _read(parent, name):
    descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    with os.fdopen(descriptor, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_BYTES:
            raise MediaWorkflowError("PATH_CONFLICT", "STRM 文件类型或大小超出允许范围")
        data = source.read(_MAX_BYTES + 1)
        latest = os.fstat(source.fileno())
    if len(data) > _MAX_BYTES or (info.st_size, info.st_mtime_ns, info.st_ctime_ns) != (latest.st_size, latest.st_mtime_ns, latest.st_ctime_ns):
        raise MediaWorkflowError("PATH_CONFLICT", "STRM 文件读取期间已变更")
    return data, _identity(info)


def _files(root, roots):
    pending = [("", root)]
    total = 0
    try:
        while pending:
            prefix, folder = pending.pop()
            with directory(folder, roots) as (fd, _), os.scandir(fd) as listing:
                for entry in sorted(listing, key=lambda item: item.name):
                    relative = prefix + entry.name
                    if entry.is_symlink():
                        if Path(entry.name).suffix.lower() == ".strm":
                            raise MediaWorkflowError("PATH_OUTSIDE_ALLOWED_ROOT", "STRM 文件不能是符号链接")
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        pending.append((relative + "/", folder / entry.name))
                    elif Path(entry.name).suffix.lower() == ".strm":
                        total += 1
                        if total > _MAX_FILES:
                            raise MediaWorkflowError("VALIDATION_ERROR", "每个 STRM 转换任务最多处理 5000 个文件")
                        data, identity = _read(fd, entry.name)
                        yield relative, data, identity
    except FileNotFoundError:
        raise MediaWorkflowError("NOT_FOUND", "STRM 目录或文件不存在") from None
    except OSError:
        raise MediaWorkflowError("PATH_CONFLICT", "无法读取 STRM 目录或文件") from None


def browse(path: str, roots):
    folders = []
    if not path:
        for root in sorted(set(roots)):
            with suppress(FileNotFoundError):
                with directory(root, roots):
                    folders.append({"name": root.name or "/", "path": str(root)})
        return {"current_path": "", "parent_path": None, "directories": folders}
    root = Path(path)
    try:
        with directory(root, roots) as (fd, _), os.scandir(fd) as listing:
            folders = sorted(
                ({"name": item.name, "path": str(root / item.name)} for item in listing if item.is_dir(follow_symlinks=False)),
                key=lambda item: item["name"],
            )
    except FileNotFoundError:
        raise MediaWorkflowError("NOT_FOUND", "STRM 目录不存在") from None
    parent = None if root in roots else str(root.parent)
    return {"current_path": str(root), "parent_path": parent, "directories": folders}


def samples(path: str, roots):
    files = _files(Path(path), roots)
    try:
        sample = next(files, None)
    finally:
        files.close()
    if sample is None:
        raise MediaWorkflowError("NOT_FOUND", "目录下没有 STRM 文件")
    relative, data, _ = sample
    url = _readable_url(data)
    return {"sample_file": relative, "sample_url": url, "params": url_parameters(url)}


def manifest(root, roots, mappings, replacement):
    files = []
    for relative, data, identity in _files(root, roots):
        item = {"path": relative, "before": sha256(data).hexdigest(), "identity": identity}
        try:
            converted = convert_content(data, mappings, replacement)
            if len(converted) > _MAX_BYTES:
                raise MediaWorkflowError("VALIDATION_ERROR", "转换后的 STRM 超出大小限制")
            item["after"] = sha256(converted).hexdigest()
        except MediaWorkflowError as exc:
            item["error"] = exc.code
        files.append(item)
    return files


def apply_file(root, roots, item, mappings, replacement, *, operation, dispatched, cancel=False):
    try:
        with output_parent(root, item["path"], roots) as (parent, name):
            staged = ".strm-convert-" + sha256(operation.encode()).hexdigest()[:32]
            if dispatched:
                _discard_stage(parent, staged)
            data, identity = _read(parent, name)
            current = sha256(data).hexdigest()
            if current == item["after"] and (dispatched or current == item["before"] and identity == item["identity"]):
                return "unchanged" if item["before"] == item["after"] else "converted"
            if (current, identity) != (item["before"], item["identity"]):
                raise MediaWorkflowError("PATH_CONFLICT", "STRM 文件在创建任务后已变更")
            if cancel:
                return "cancelled"
            content = convert_content(data, mappings, replacement)
            if sha256(content).hexdigest() != item["after"]:
                raise MediaWorkflowError("PATH_CONFLICT", "STRM 转换内容与任务快照不符")
            _replace(parent, name, identity, data, content, staged)
            return "converted"
    except FileNotFoundError:
        raise MediaWorkflowError("PATH_CONFLICT", "STRM 文件在创建任务后已移除") from None
    except OSError as exc:
        raise MediaWorkflowError("PATH_CONFLICT", "STRM 文件无法安全替换") from exc


def _discard_stage(parent, staged):
    try:
        stage_info = os.stat(staged + ".private", dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return
    identity = _identity(stage_info)
    with staging_directory(parent, staged, identity=identity) as stage, os.scandir(stage) as entries:
        for item in entries:
            if item.name != staged or not item.is_file(follow_symlinks=False):
                raise MediaWorkflowError("PATH_CONFLICT", "STRM 转换暂存目录包含无法识别的文件")
            os.unlink(staged, dir_fd=stage)
    remove_staging_directory(parent, staged, identity)


def _replace(parent, name, identity, before, content, staged):
    with staging_directory(parent, staged, create=True) as stage:
        stage_identity = _identity(os.fstat(stage))
        try:
            with os.fdopen(os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=stage), "wb") as target:
                target.write(content)
                target.flush()
                os.fsync(target.fileno())
                replacement = _identity(os.fstat(target.fileno()))
            preserve_access(parent, name, identity, stage, staged, replacement)
            if _read(parent, name) != (before, identity):
                raise MediaWorkflowError("PATH_CONFLICT", "STRM 文件在写入前已变更")
            os.replace(staged, name, src_dir_fd=stage, dst_dir_fd=parent)
            os.fsync(parent)
        finally:
            with suppress(FileNotFoundError):
                os.unlink(staged, dir_fd=stage)
            remove_staging_directory(parent, staged, stage_identity)
