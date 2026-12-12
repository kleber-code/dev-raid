"""Files in the chat: save an upload, find it again to serve it, and read the "[image] <path>" / "[file] <path>" lines
of a message.

Every file lives in an uploads folder: <project>/.raid/uploads for a project channel, DATA/uploads/<channel> for #main,
#deploy and the others. Only those folders are ever served (web.py GET /api/file). A file is addressed by
"<channel>/<file name>", never by a path, so nothing outside them can be asked for."""
import base64, os, re, stat, tempfile, time, unicodedata
from pathlib import Path
from urllib.parse import quote

from . import core

MAX_UPLOAD = 25 * 1024 * 1024                                # bytes of the file itself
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


def save(channel, name, raw):
    """bytes -> <uploads>/<time stamp>-<safe name>.<ext>: a new file, never executable, never outside the folder.
    Images are told by their content; anything else needs an allowed extension. Returns {abs, path, bytes, type,
    kind: image|file, name, line (what goes in the message), url}"""
    if not raw: raise ValueError("empty file")
    if len(raw) > MAX_UPLOAD: raise ValueError("file too big (max 25 MB)")
    base = str(name or "").replace("\\", "/").rsplit("/", 1)[-1]
    stem, dot, ext = base.rpartition(".")
    if not dot: stem, ext = base, ""
    ext = ext.lower()
    img = image_kind(raw)
    if img: ext = img
    elif ext in IMAGE_EXTS: raise ValueError("this is not a real png, jpg, webp or gif image")
    elif ext not in FILE_TYPES: raise ValueError(f"this file type is not allowed{f' (.{ext[:12]})' if ext else ''}")
    scope = scope_of(channel)
    d, root = folder(scope)
    d.mkdir(parents=True, exist_ok=True)
    try:                                                     # never committed into a project by accident
        fd = os.open(d / ".gitignore", os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o644)
        with os.fdopen(fd, "w") as fh: fh.write("*\n")
    except FileExistsError: pass
    stamp, stem = time.strftime("%Y%m%d-%H%M%S"), _stem(stem) or ("image" if img else "file")
    for i in range(100):
        f = d / f"{stamp}{'-' + str(i) if i else ''}-{stem}.{ext}"
        try: fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o644)
        except FileExistsError: continue
        with os.fdopen(fd, "wb") as fh: fh.write(raw)
        kind = "image" if img else "file"
        return {"abs": str(f), "path": str(f.relative_to(root)), "bytes": len(raw), "type": ext, "kind": kind,
                "name": display_name(f.name), "line": f"[{kind}] {f}", "url": file_url(scope, f.name)}
    raise ValueError("could not name the file")


def save_base64(channel, name, data):
    """the same, from base64 or a data: URL"""
    data = str(data or "")
    if data.startswith("data:") and "," in data[:200]: data = data.split(",", 1)[1]
    if len(data) > MAX_UPLOAD * 4 // 3 + 8: raise ValueError("file too big (max 25 MB)")
    try: raw = base64.b64decode(data, validate=True)
    except ValueError: raise ValueError("the file is not valid base64")
    return save(channel, name, raw)


# ---------------------------------------------------------------- read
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
    found = []
    for p in paths:
        real = os.path.realpath(os.path.expanduser(p))        # links are followed first, then the place is checked
        try: fd = os.open(real, os.O_RDONLY | _NOFOLLOW | os.O_NONBLOCK)
        except OSError: raise ValueError(f"no such file: {p}")
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            os.close(fd); raise ValueError(f"not a file: {p}")
        with os.fdopen(fd, "rb") as fh:
            if not _allowed_source(real, project, st): raise ValueError(f"only files of this project or /tmp can be sent: {p}")
            if st.st_size > MAX_UPLOAD: raise ValueError(f"file too big (max 25 MB): {p}")
            raw = fh.read(MAX_UPLOAD + 1)
        name = os.path.basename(real)
        if not image_kind(raw) and name.rsplit(".", 1)[-1].lower() not in FILE_TYPES:
            raise ValueError(f"this file type is not allowed: {p}")
        if not raw: raise ValueError(f"empty file: {p}")
        found.append((name, raw))
    return [save(project, name, raw)["line"] for name, raw in found]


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
