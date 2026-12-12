"""Files in the chat: save an upload, find it again to serve it, and read the "[image] <path>" / "[file] <path>" lines
of a message.

Every file lives in an uploads folder: <project>/.raid/uploads for a project channel, DATA/uploads/<channel> for #main,
#deploy and the others. Only those folders are ever served (web.py GET /api/file). A file is addressed by
"<channel>/<file name>", never by a path, so nothing outside them can be asked for."""
import base64, io, os, re, shutil, stat, tempfile, time, unicodedata
from pathlib import Path
from urllib.parse import quote

from . import core

MAX_UPLOAD = 500 * 1024 * 1024                               # bytes of one file, streamed to disk
MAX_JSON_UPLOAD = 25 * 1024 * 1024                           # sent as base64 inside JSON: it sits in memory
MIN_FREE = 5 * 1024 ** 3                                     # disk space an upload must leave free (production server)
CHUNK = 1 << 20
MAX_ATTACH = 10                                              # files in one agent message
UPLOADS = Path(".raid") / "uploads"
IMAGE_TYPES = ((b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpg"), (b"GIF87a", "gif"), (b"GIF89a", "gif"))
IMAGE_EXTS = ("png", "jpg", "jpeg", "gif", "webp")
# what may be uploaded besides images, and the type it is downloaded as (never anything a browser would run)
FILE_TYPES = {
    "pdf": "application/pdf", "txt": "text/plain", "md": "text/markdown", "csv": "text/csv", "tsv": "text/tab-separated-values",
    "json": "application/json", "log": "text/plain", "yaml": "text/plain", "yml": "text/plain", "toml": "text/plain",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "doc": "application/msword", "xls": "application/vnd.ms-excel", "ppt": "application/vnd.ms-powerpoint",
    "odt": "application/vnd.oasis.opendocument.text", "ods": "application/vnd.oasis.opendocument.spreadsheet",
    "zip": "application/zip", "gz": "application/gzip", "tar": "application/x-tar", "7z": "application/x-7z-compressed",
    "mp3": "audio/mpeg", "m4a": "audio/mp4", "ogg": "audio/ogg", "opus": "audio/ogg", "wav": "audio/wav", "flac": "audio/flac",
    "aac": "audio/aac", "mp4": "video/mp4", "m4v": "video/mp4", "webm": "video/webm", "mov": "video/quicktime",
    "mkv": "video/x-matroska", "heic": "image/heic",
}
LINE_RE = re.compile(r"\[(?:image|file)\] (/.+?)[ \t]*")
_STAMP = re.compile(r"^\d{8}-\d{6}(?:-\d{1,2})?-")
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def image_kind(raw):
    """'png' | 'jpg' | 'gif' | 'webp' from the file's first bytes (never from its name), or None"""
    for magic, kind in IMAGE_TYPES:
        if raw.startswith(magic): return kind
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP": return "webp"
    return None


def content_type(head, name):
    """(Content-Type, is an image) of a stored file"""
    kind = image_kind(head)
    if kind: return "image/" + ("jpeg" if kind == "jpg" else kind), True
    return FILE_TYPES.get(name.rsplit(".", 1)[-1].lower(), "application/octet-stream"), False


def display_name(filename):
    """the stored name without the time stamp in front of it"""
    return _STAMP.sub("", filename) or filename


def file_url(scope, filename):
    return "/api/file?id=" + quote(f"{scope}/{filename}", safe="")


# ---------------------------------------------------------------- the folders
def channel_keys():
    from . import crew
    return [crew.GENERAL, crew.DEPLOY, crew.TASKS, *(crew.super_channel(t) for t in crew.SUPER)]


def scope_of(channel):
    """a project name or a channel ("general", "main", "_deploy"...) -> the scope its files belong to"""
    from . import crew
    ch = {"general": crew.GENERAL, "main": crew.GENERAL, "deploy": crew.DEPLOY}.get(channel, channel)
    if ch in channel_keys(): return ch
    if not str(ch).startswith("_") and isinstance(core.load_projects().get(ch), dict): return ch
    raise ValueError("unknown project")


def folder(scope):
    """(the uploads folder of a scope, the folder it must stay inside). Raises when a link points somewhere else.
    Nothing is created."""
    scope = scope_of(scope)
    if scope.startswith("_"):
        root = core.DATA.resolve(); d = root / "uploads" / scope
    else:
        base = None if core.load_projects()[scope].get("host") else core.pdir(scope)
        if not base or not os.path.isdir(base): raise ValueError("this project has no folder here")
        root = Path(base).resolve(); d = root / UPLOADS
    real = d.resolve()
    if not real.is_relative_to(root): raise ValueError("the uploads folder points outside the project")
    return real, root


# ---------------------------------------------------------------- save
def _stem(name):
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9_-]+", "-", plain).strip("-")[:48]


def _named(name, head):
    """(safe stem, extension, image kind or None) of a file called name that starts with head; raises when not allowed"""
    base = str(name or "").replace("\\", "/").rsplit("/", 1)[-1]
    stem, dot, ext = base.rpartition(".")
    if not dot: stem, ext = base, ""
    ext = ext.lower()
    img = image_kind(head)
    if img: ext = img
    elif ext in IMAGE_EXTS: raise ValueError("this is not a real png, jpg, webp or gif image")
    elif ext not in FILE_TYPES: raise ValueError(f"this file type is not allowed{f' (.{ext[:12]})' if ext else ''}")
    return _stem(stem) or ("image" if img else "file"), ext, img


def _check_space(path, coming):
    if shutil.disk_usage(path).free - coming < MIN_FREE: raise ValueError("not enough disk space on the server")


def _sweep(d):
    """a killed server leaves half-written uploads behind: drop the ones nobody has touched for a day"""
    for f in d.glob(".up-*.part"):
        try:
            if time.time() - f.lstat().st_mtime > 86400: f.unlink()
        except OSError: pass


def save(channel, name, raw):
    """the same as save_stream, for bytes already in memory"""
    return save_stream(channel, name, io.BytesIO(raw), len(raw))


def save_stream(channel, name, src, size):
    """size bytes read from src -> <uploads>/<time stamp>-<safe name>.<ext>: a new file, never executable, never outside
    the folder. Written in chunks to a hidden temp file, then renamed: a half upload is never served. Images are told by
    their content; anything else needs an allowed extension. Returns {abs, path, bytes, type, kind: image|file, name,
    line (what goes in the message), url}"""
    if size <= 0: raise ValueError("empty file")
    if size > MAX_UPLOAD: raise ValueError("file too big (max 500 MB)")
    head = b""
    while len(head) < min(size, 16):
        more = src.read(min(size, 16) - len(head))
        if not more: raise ValueError("the upload was cut off")
        head += more
    stem, ext, img = _named(name, head)
    scope = scope_of(channel)
    d, root = folder(scope)
    _check_space(root, size)
    d.mkdir(parents=True, exist_ok=True)
    try:                                                     # never committed into a project by accident
        fd = os.open(d / ".gitignore", os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o644)
        with os.fdopen(fd, "w") as fh: fh.write("*\n")
    except FileExistsError: pass
    _sweep(d)
    fd, tmp = tempfile.mkstemp(prefix=".up-", suffix=".part", dir=d)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(head); left = size - len(head)
            while left > 0:
                chunk = src.read(min(left, CHUNK))
                if not chunk: raise ValueError("the upload was cut off")
                _check_space(d, left)                        # others may be filling the disk at the same time
                fh.write(chunk); left -= len(chunk)
            os.fchmod(fh.fileno(), 0o644)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for i in range(100):
            f = d / f"{stamp}{'-' + str(i) if i else ''}-{stem}.{ext}"
            try: os.close(os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o644))   # takes the name
            except FileExistsError: continue
            os.replace(tmp, f)
            kind = "image" if img else "file"
            return {"abs": str(f), "path": str(f.relative_to(root)), "bytes": size, "type": ext, "kind": kind,
                    "name": display_name(f.name), "line": f"[{kind}] {f}", "url": file_url(scope, f.name)}
        raise ValueError("could not name the file")
    finally:
        try: os.unlink(tmp)                                  # already renamed when all went well
        except FileNotFoundError: pass


def save_base64(channel, name, data):
    """the same, from base64 or a data: URL"""
    data = str(data or "")
    if data.startswith("data:") and "," in data[:200]: data = data.split(",", 1)[1]
    if len(data) > MAX_JSON_UPLOAD * 4 // 3 + 8: raise ValueError("file too big (max 25 MB in JSON)")
    try: raw = base64.b64decode(data, validate=True)
    except ValueError: raise ValueError("the file is not valid base64")
    if len(raw) > MAX_JSON_UPLOAD: raise ValueError("file too big (max 25 MB in JSON)")
    return save(channel, name, raw)


# ---------------------------------------------------------------- read
def byte_range(header, size):
    """a Range header -> (first, last) byte, None to send the whole file (no header, or one we do not serve: several
    ranges, other units), or False when the range is outside the file"""
    m = re.fullmatch(r"\s*bytes\s*=\s*(\d{0,18})\s*-\s*(\d{0,18})\s*", header or "")
    if not m or not (m[1] or m[2]): return None
    if not m[1]:                                             # bytes=-n: the last n bytes
        n = int(m[2])
        return (max(0, size - n), size - 1) if n and size else False
    first, last = int(m[1]), int(m[2]) if m[2] else size - 1
    if m[2] and last < first: return None
    return (first, min(last, size - 1)) if first < size else False


def open_upload(fid):
    """"<scope>/<file name>" -> (open file descriptor, size, scope, file name); LookupError for anything else"""
    scope, sep, name = str(fid or "").rpartition("/")
    if not sep or not name or name.startswith(".") or "\\" in name or "\0" in name: raise LookupError("not found")
    try:
        d, _ = folder(scope)
        fd = os.open(d / name, os.O_RDONLY | _NOFOLLOW | os.O_NONBLOCK)
    except (ValueError, OSError): raise LookupError("not found")
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode):
        os.close(fd); raise LookupError("not found")
    return fd, st.st_size, scope_of(scope), name


def _folders():
    """{uploads folder: scope} of every channel and project here"""
    out = {}
    for scope in [*channel_keys(), *(p for p in core.load_projects() if not p.startswith("_"))]:
        try: out[str(folder(scope)[0])] = scope
        except (ValueError, OSError, AttributeError): continue
    return out


def parse(text, folders=None):
    """a message -> (the text without its file lines, [{kind, name, size, url, line}]). A line counts only when it names
    a real file inside an uploads folder; any other stays in the text. folders: a cache for many messages ({})"""
    if "[image] /" not in text and "[file] /" not in text: return text, []
    folders = {} if folders is None else folders
    if not folders: folders.update(_folders())
    keep, out = [], []
    for line in text.split("\n"):
        m = LINE_RE.fullmatch(line.strip())
        att = _attachment(m.group(1), folders) if m and len(out) < 20 else None
        if att: out.append({**att, "line": line.strip()})
        else: keep.append(line)
    return "\n".join(keep).strip(), out


def _attachment(path, folders):
    try:
        parent, name = os.path.split(path)
        scope = folders.get(os.path.realpath(parent))
        if not scope or name.startswith("."): return None
        fd = os.open(os.path.join(parent, name), os.O_RDONLY | _NOFOLLOW | os.O_NONBLOCK)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode): return None
            head = os.read(fd, 16)
        finally:
            os.close(fd)
    except (OSError, ValueError):
        return None
    return {"kind": "image" if image_kind(head) else "file", "name": display_name(name), "size": st.st_size,
            "url": file_url(scope, name)}


# ---------------------------------------------------------------- files an agent sends
def _allowed_source(real, project, st):
    """an agent may attach from its project (and its worktrees), or its own files in the temp folder"""
    d = None if (core.load_projects().get(project) or {}).get("host") else core.pdir(project)
    if d:
        d = os.path.realpath(d)
        if any(real.startswith(b + os.sep) for b in (d, d + "-wt")): return True
    temps = {os.path.realpath(t) for t in ("/tmp", tempfile.gettempdir())}
    return st.st_uid == os.getuid() and any(real.startswith(t + os.sep) for t in temps)


def attach(project, paths):
    """copy an agent's files into the project's uploads -> the message lines. All are checked before any is copied."""
    if core.CALLER.get(): raise ValueError("files can only be attached by an agent on this machine")
    if not isinstance(paths, list) or not all(isinstance(p, str) and p for p in paths): raise ValueError("files: a list of paths")
    if len(paths) > MAX_ATTACH: raise ValueError(f"at most {MAX_ATTACH} files in one message")
    found, saved = [], []                                    # found: (open file, name, size)
    try:
        for p in paths:
            real = os.path.realpath(os.path.expanduser(p))    # links are followed first, then the place is checked
            try: fd = os.open(real, os.O_RDONLY | _NOFOLLOW | os.O_NONBLOCK)
            except OSError: raise ValueError(f"no such file: {p}")
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                os.close(fd); raise ValueError(f"not a file: {p}")
            fh = os.fdopen(fd, "rb"); name = os.path.basename(real); found.append((fh, name, st.st_size))
            if not _allowed_source(real, project, st): raise ValueError(f"only files of this project or /tmp can be sent: {p}")
            if st.st_size > MAX_UPLOAD: raise ValueError(f"file too big (max 500 MB): {p}")
            if not st.st_size: raise ValueError(f"empty file: {p}")
            if not image_kind(os.pread(fd, 16, 0)) and name.rsplit(".", 1)[-1].lower() not in FILE_TYPES:
                raise ValueError(f"this file type is not allowed: {p}")
        if found:
            _check_space(folder(project)[1], sum(size for _, _, size in found))
        for fh, name, size in found: saved.append(save_stream(project, name, fh, size))
    except BaseException:
        for s in saved: Path(s["abs"]).unlink(missing_ok=True)   # all or nothing
        raise
    finally:
        for fh, _, _ in found: fh.close()
    return [s["line"] for s in saved]


IMG_MENTION = re.compile(r"(?<![\w/.\]-])((?:~|/)?[\w.\-/]*[\w-]\.(?:png|jpe?g|gif|webp))\b", re.I)
_SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".raid", "dist", "build", ".next", ".godot"}


def mentioned_images(project, text, limit=4):
    """image paths an agent NAMED in plain text ("fotos/pagina-ia.png", "/tmp/shot.png") -> real files of its project
    (a relative path may start in a subfolder: docs/canal/fotos/pagina-ia.png), so the chat shows them, not the name"""
    if "[image] /" in text: return []                         # it attached them itself
    d = None if (core.load_projects().get(project) or {}).get("host") else core.pdir(project)
    out = []
    for m in IMG_MENTION.finditer(text or ""):
        rel = m.group(1)
        cands = [os.path.expanduser(rel)] if rel.startswith(("/", "~")) else ([os.path.join(d, rel)] if d else [])
        if d and not rel.startswith(("/", "~")) and not os.path.isfile(cands[0]):
            n = 0
            for root, dirs, fs in os.walk(d):                 # a short walk: the path from a subfolder
                dirs[:] = [x for x in dirs if x not in _SKIP_DIRS]
                n += len(fs)
                cand = os.path.join(root, rel)
                if os.path.isfile(cand): cands = [cand]; break
                if n > 20000: break
        for c in cands:
            real = os.path.realpath(c)
            if os.path.isfile(real) and real not in out: out.append(real)
        if len(out) >= limit: break
    return out


# ---------------------------------------------------------------- generated images
def generate(channel, prompt):
    """an image from a description (OpenRouter), saved in the channel's uploads"""
    from . import llm
    prompt = str(prompt or "").strip()[:4000]
    if not prompt: raise ValueError("describe the image you want")
    scope = scope_of(channel); folder(scope)                  # a bad channel fails before money is spent
    model = (core.load_config().get("web") or {}).get("image_model") or llm.IMAGE_MODEL
    try: raw = llm.generate_image(prompt, model)
    except llm.LLMError as e: raise ValueError(str(e))
    if not image_kind(raw): raise ValueError("the model did not return a png, jpg, webp or gif image")
    return save(scope, _stem(prompt)[:40] or "image", raw)
