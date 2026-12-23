"""Judging a ZIP before anything is unpacked (spec 3.6 and 5.4). The file is untrusted. `open_zip` reads its index and
`check_zip` holds that against the rules; both only read. A ZIP that breaks a rule is refused as a whole.

Sizes in the index are claims. The size, ratio and disk space rules rest on them, so whoever unpacks must hold the
bytes that really come out against the same limits."""
import os
import posixpath
import re
import stat
import struct
import zipfile
import zlib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from studio.analysis.roots import MAX_DEPTH
from studio.errors import PathOutsideProject, ZipRefused
from studio.files.move import MAX_FULL_PATH, _length
from studio.files.pathguard import validate_name
from studio.files.upload import MAX_UPLOAD_BYTES

MiB = 1024 * 1024
GiB = 1024 * MiB
MAX_FOLDER_PATH = 247  # without long paths, Windows makes no folder with a longer one: 260 less an 8.3 name and a null

_LOCAL = struct.Struct("<4s5H3L2H")
_CENTRAL = struct.Struct("<4s6H3L5H2L")
_END = struct.Struct("<4s4H2LH")
_END64_LOCATOR = struct.Struct("<4sLQL")
_END64 = struct.Struct("<4sQ2H2L4Q")
_EXTRA = struct.Struct("<HH")
_MAX_COMMENT = 0xFFFF
_MAX_EXTRA_FIELDS = 64  # of one entry; tools write a few. zipfile's time grows with their number squared
_UNICODE_PATH = 0x7075

_UTF8 = 0x800
_ENCRYPTED = 0x1 | 0x40 | 0x2000  # ordinary, strong, and strong with hidden local headers
_PATCH = 0x20  # the data is a difference to another file
_REPARSE_POINT = 0x400

# Names Windows keeps for devices, by its documentation, that `validate_name` lets through.
_MORE_RESERVED = {"CONIN$", "CONOUT$", *(f"{port}{n}" for port in ("COM", "LPT") for n in "¹²³")}
_MACOSX = os.path.normcase("__MACOSX")
_LEFT_OUT = {os.path.normcase(name) for name in (".DS_Store", "Thumbs.db")}
_MAX_LISTED = 10
_MAX_SHOWN = 300  # characters of a listed name


@dataclass(frozen=True)
class ZipLimits:
    zip_bytes: int = MAX_UPLOAD_BYTES
    file_bytes: int = 512 * MiB
    total_bytes: int = 2 * GiB
    entries: int = 20_000  # folders included, also those that only show in the paths of files
    ratio: int = 200
    ratio_from_bytes: int = 10 * MiB  # unpacked; the ratio of a smaller file doesn't matter
    spare_bytes: int = 100 * MiB
    index_bytes: int = 64 * MiB
    path_chars: int = MAX_FULL_PATH
    folder_chars: int = MAX_FOLDER_PATH


@dataclass(frozen=True)
class ZipFileEntry:
    info: zipfile.ZipInfo  # to read the data with; its own `filename` was not checked
    rel: str  # with `/`, after a single top folder is dropped


@dataclass(frozen=True)
class ZipPlan:
    files: tuple[ZipFileEntry, ...]
    folders: tuple[str, ...]  # every folder to make, each after the one it is in
    total_bytes: int  # of `files`, as declared
    has_tex: bool
    guessed_name: str | None  # an example of a name read as code page 437, which may be wrong


@dataclass(frozen=True)
class _Entry:
    info: zipfile.ZipInfo
    raw: bytes  # the name as stored
    name: str
    guessed: bool

    @property
    def path(self) -> str:
        return self.name.replace("\\", "/")

    @property
    def is_folder(self) -> bool:
        return self.path.endswith("/")


def _refuse(reason: str, message: str, entries: Iterable[str] = (), limit: int | None = None) -> ZipRefused:
    listed = list(dict.fromkeys(entries))[:_MAX_LISTED]
    return ZipRefused(message, {"reason": reason, "limit": limit, "entries": [
        name if len(name) <= _MAX_SHOWN else name[:_MAX_SHOWN] + "…" for name in listed]})


def _damaged(message: str, entries: Iterable[str] = ()) -> ZipRefused:
    return _refuse("damaged", message, entries)


# ---- The index ----------------------------------------------------------------------------------

def _find_end(f: BinaryIO, size: int) -> tuple[int, tuple]:
    """The position and fields of the end record, if there is exactly one that zipfile would find as well."""
    f.seek(max(size - _END.size - _MAX_COMMENT, 0))
    start, tail = f.tell(), f.read(_END.size + _MAX_COMMENT)
    marks = [m.start() for m in re.finditer(b"PK\5\6", tail)]
    if not marks:
        f.seek(0)
        if f.read(4) == b"PK\3\4":
            raise _damaged("The ZIP is cut off: its end is missing")
        raise _refuse("not_a_zip", "The file is not a ZIP")
    # A mark inside a packed file is common (a ZIP in the ZIP), but only the real record ends with the file.
    fits = [at for at in marks if at + _END.size <= len(tail)
            and at + _END.size + _END.unpack_from(tail, at)[-1] == len(tail)]
    if len(fits) != 1 or fits[0] != marks[-1]:
        raise _damaged("The end of the ZIP is damaged")
    return start + fits[0], _END.unpack_from(tail, fits[0])


def _read_end64(f: BinaryIO, end_at: int, old: tuple[int, ...]) -> tuple[int, tuple[int, ...]] | None:
    """The position and values (count, index size, index offset) of the ZIP64 end record, if there is one. It must be
    where zipfile looks for it, and agree with the values of the old record."""
    locator_at = end_at - _END64_LOCATOR.size
    if locator_at < 0:
        return None
    f.seek(locator_at)
    mark, disk, record_at, disks = _END64_LOCATOR.unpack(f.read(_END64_LOCATOR.size))
    if mark != b"PK\6\7":
        return None
    if disk == 0 and disks <= 1 and record_at == locator_at - _END64.size:
        f.seek(record_at)
        mark, length, _, _, disk, index_disk, here, *values = _END64.unpack(f.read(_END64.size))
        if (mark == b"PK\6\6" and length == _END64.size - 12 and disk == index_disk == 0 and here == values[0]
                and all(v in (new, unset) for v, new, unset in zip(old, values, (0xFFFF, 0xFFFFFFFF, 0xFFFFFFFF)))):
            return record_at, tuple(values)
    raise _damaged("The end of the ZIP is damaged")


def _extra_fields(extra: bytes) -> Iterator[tuple[int, bytes]]:
    at = 0
    while at + _EXTRA.size <= len(extra):  # up to 3 bytes of padding are ignored, as zipfile does
        kind, length = _EXTRA.unpack_from(extra, at)
        at += _EXTRA.size
        if at + length > len(extra):
            raise _damaged("The ZIP's index is damaged")
        yield kind, extra[at:at + length]
        at += length


def _check_index(index: bytes, count: int) -> None:
    """Refuse an index that doesn't hold exactly `count` entries, or would keep zipfile busy for long."""
    at = found = 0
    while at < len(index):
        if found == count or at + _CENTRAL.size > len(index):
            raise _damaged("The ZIP's index is damaged")
        mark, *_, name, extra, comment, _, _, _, _ = _CENTRAL.unpack_from(index, at)
        if mark != b"PK\1\2":
            raise _damaged("The ZIP's index is damaged")
        extra_at = at + _CENTRAL.size + name
        at = extra_at + extra + comment
        for n, _ in enumerate(_extra_fields(index[extra_at:extra_at + extra])):
            if n == _MAX_EXTRA_FIELDS:
                raise _damaged("The ZIP's index is damaged")
        found += 1
    if at != len(index) or found != count:
        raise _damaged("The ZIP's index is damaged")


def open_zip(f: BinaryIO, limits: ZipLimits = ZipLimits()) -> zipfile.ZipFile:
    """Open a ZIP for `check_zip`. Its end record and index are checked before zipfile reads them, so that a hostile
    one costs little, and so that zipfile can't take another index than the one checked."""
    size = f.seek(0, os.SEEK_END)
    if size > limits.zip_bytes:
        raise _refuse("too_large", "The ZIP file is too large", limit=limits.zip_bytes)
    end_at, (_, disk, index_disk, here, *values, _) = _find_end(f, size)
    end64 = _read_end64(f, end_at, tuple(values))
    index_end, (count, index_size, index_at) = end64 or (end_at, values)
    if disk not in (0, 0xFFFF) or index_disk not in (0, 0xFFFF) or here != values[0]:
        raise _damaged("The ZIP is one part of several")
    if count > limits.entries:
        raise _refuse("too_many", "The ZIP has too many files and folders", limit=limits.entries)
    if index_at + index_size != index_end:
        raise _damaged("The ZIP's index is not where the ZIP says")
    if index_size > limits.index_bytes:
        raise _refuse("too_large", "The ZIP's list of files is too large", limit=limits.index_bytes)
    f.seek(index_at)
    _check_index(f.read(index_size), count)
    try:
        zf = zipfile.ZipFile(f)
    except (zipfile.BadZipFile, NotImplementedError, ValueError, struct.error) as exc:  # a bad name is a ValueError
        raise _damaged("The ZIP's index is damaged") from exc
    if zf.start_dir != index_at or len(zf.filelist) != count:
        zf.close()
        raise _damaged("The ZIP's index is damaged")
    return zf


# ---- Names --------------------------------------------------------------------------------------

def _read_entry(info: zipfile.ZipInfo) -> _Entry:
    """The entry with its whole name: zipfile's `filename` ends at a null and has other separators."""
    name, guessed = info.orig_filename, False
    if info.flag_bits & _UTF8:
        raw = name.encode("utf-8")
    else:
        raw = name.encode("cp437")  # how zipfile read it; every byte has a character, so nothing is lost
        try:
            name = raw.decode("utf-8")
        except UnicodeDecodeError:
            guessed = True
    for kind, data in _extra_fields(info.extra):
        # version 1, and made for this name; zipfile has refused one that is too short or not UTF-8
        if kind == _UNICODE_PATH and data[0] == 1 and data[5:] and data[1:5] == struct.pack("<L", zlib.crc32(raw)):
            name, guessed = data[5:].decode("utf-8"), False
    return _Entry(info, raw, name, guessed)


def _name_fault(part: str) -> str | None:
    """The code of what is wrong with one part of a path."""
    if part in ("", ".", ".."):
        return "bad_path"
    try:
        validate_name(part)
    except PathOutsideProject:
        return "bad_name"
    return "bad_name" if part.split(".")[0].rstrip().upper() in _MORE_RESERVED else None


@dataclass
class _Node:
    """One file or folder, whatever the case in which entries spell it."""
    name: str
    fault: str | None  # its own or that of a folder above it
    in_macosx: bool  # it is in a `__MACOSX` folder
    first: _Entry  # the first entry that names it or something in it
    folder: _Entry | None = None  # the first entry that uses it as a folder
    own: _Entry | None = None  # the entry that stands for it


class _Tree:
    """All paths of the ZIP. Each part of a path costs one lookup, and a name is checked only once per folder."""

    def __init__(self, limit: int):
        self.limit = limit
        self.nodes: list[_Node] = [_Node("", None, False, None)]  # the first is the top
        self.ids: dict[tuple[int, str], int] = {}  # (folder, name as spelled)
        self.folded: dict[tuple[int, str], int] = {}  # (folder, name as Windows compares it)
        self.clashes: dict[str, None] = {}  # names, in order; no more than are listed

    def _clash(self, *entries: _Entry) -> None:
        if len(self.clashes) < _MAX_LISTED:
            self.clashes.update(dict.fromkeys(e.name for e in entries))

    def add(self, entry: _Entry) -> _Node:
        parts = entry.path.removesuffix("/").split("/")
        at = 0
        for n, part in enumerate(parts):
            above, at = at, self.ids.get((at, part), 0)
            if not at:
                at = self._new(above, part, entry)
            node = self.nodes[at]
            if n < len(parts) - 1 or entry.is_folder:
                if node.folder is None:
                    node.folder = entry
                    if node.own and not node.own.is_folder:
                        self._clash(node.own, entry)
        if node.own or (node.folder and not entry.is_folder):
            self._clash(node.own or node.folder, entry)
        node.own = node.own or entry
        return node

    def _new(self, above: int, part: str, entry: _Entry) -> int:
        folder, key = self.nodes[above], os.path.normcase(part)
        at = self.folded.get((above, key))
        if at is not None:  # there already, in another case
            self._clash(self.nodes[at].first, entry)
            return at
        at = self.folded[above, key] = self.ids[above, part] = len(self.nodes)
        if at > self.limit:
            raise _refuse("too_many", "The ZIP has too many files and folders", limit=self.limit)
        fault = _name_fault(part)
        if folder.fault == "bad_path" or fault is None:
            fault = folder.fault
        self.nodes.append(_Node(part, fault, folder.in_macosx or os.path.normcase(folder.name) == _MACOSX,
                                entry))
        return at


def _path_fault(entry: _Entry, node: _Node) -> str | None:
    if entry.path.startswith("/") or re.match(r"[A-Za-z]:", entry.path):  # as `resolve_in_project` has it
        return "bad_path"
    return node.fault


def _is_left_out(entry: _Entry, node: _Node) -> bool:
    key = os.path.normcase(node.name)
    return node.in_macosx or (key == _MACOSX if entry.is_folder else key in _LEFT_OUT)


# ---- The rules ----------------------------------------------------------------------------------

def _is_special(entry: _Entry) -> bool:
    """Whether it is anything but a file or folder. The mode counts whichever system the entry says it is from."""
    kind = stat.S_IFMT(entry.info.external_attr >> 16)
    return (kind not in (0, stat.S_IFREG) and not (kind == stat.S_IFDIR and entry.is_folder)
            or bool(entry.info.external_attr & _REPARSE_POINT))


def _damaged_entries(zf: zipfile.ZipFile, entries: list[_Entry]) -> Iterator[_Entry]:
    """Entries whose data is not where the index says, runs into the next one's, or that their local header describes
    differently in a way that matters for unpacking. A local header's sizes may be missing, so they don't count."""
    ordered = sorted(entries, key=lambda e: e.info.header_offset)
    ends = [e.info.header_offset for e in ordered[1:]] + [zf.start_dir]
    for n, (entry, end) in enumerate(zip(ordered, ends)):
        info = entry.info
        stored_differs = info.compress_type == zipfile.ZIP_STORED and info.file_size != info.compress_size
        if stored_differs or (entry.is_folder and info.file_size) or info.header_offset >= zf.start_dir:
            yield entry
            continue
        zf.fp.seek(info.header_offset)
        header = zf.fp.read(_LOCAL.size + len(entry.raw))
        if len(header) < _LOCAL.size:
            yield entry
            continue
        mark, _, flags, method, *_, name_length, extra_length = _LOCAL.unpack_from(header)
        # The flag for UTF-8 says nothing about an ASCII name. zipfile can't read an entry where it matters and differs.
        same_flags = _ENCRYPTED | _PATCH | (0 if entry.raw.isascii() else _UTF8)
        if (mark != b"PK\3\4" or method != info.compress_type or (flags ^ info.flag_bits) & same_flags
                or name_length != len(entry.raw) or header[_LOCAL.size:] != entry.raw):
            yield entry
        elif info.header_offset + _LOCAL.size + name_length + extra_length + info.compress_size > end:
            yield from ordered[n:n + 2]


def check_zip(zf: zipfile.ZipFile, longest_base: int, limits: ZipLimits = ZipLimits(), *,
              free_bytes: int | None = None) -> ZipPlan:
    """What to unpack from a ZIP that `open_zip` opened, or ZipRefused for the first broken rule, in the order of spec
    3.6, with the entries that break it. `longest_base`: the length of the longest folder path the contents will be in.
    `free_bytes`: the free space where they go; None leaves that rule out."""
    entries = [_read_entry(info) for info in zf.infolist()]

    def refuse_any(reason: str, message: str, bad: Iterable[_Entry], limit: int | None = None) -> None:
        found = [e.name for e in bad]
        if found:
            raise _refuse(reason, message, found, limit)

    if sum(e.info.file_size for e in entries) > limits.total_bytes:
        raise _refuse("too_large", "The ZIP's contents are too large", limit=limits.total_bytes)
    refuse_any("file_too_large", "The ZIP holds a file that is too large",
               (e for e in entries if e.info.file_size > limits.file_bytes), limits.file_bytes)
    # Out of the table's order, so that the work below stays small: even without its top folder (a name of at most 255
    # characters), or as macOS's twin of such a file, a path of this length fits nowhere.
    refuse_any("path_too_long", "The ZIP holds a path that is too long",
               (e for e in entries if len(e.name) > limits.path_chars + 512), limits.path_chars)

    tree = _Tree(limits.entries)
    nodes = [tree.add(e) for e in entries]
    refuse_any("ratio", "The ZIP holds a file that is packed suspiciously tightly",
               (e for e in entries if e.info.file_size > limits.ratio_from_bytes
                and e.info.file_size > limits.ratio * e.info.compress_size), limits.ratio)
    faults = [_path_fault(e, node) for e, node in zip(entries, nodes)]
    refuse_any("bad_path", "The ZIP holds a path that leads out of its folder or is not valid",
               (e for e, fault in zip(entries, faults) if fault == "bad_path"))
    refuse_any("bad_name", "The ZIP holds a name that Windows can't use",
               (e for e, fault in zip(entries, faults) if fault == "bad_name"))
    refuse_any("link", "The ZIP holds a link or a special file", filter(_is_special, entries))
    refuse_any("encrypted", "The ZIP is protected with a password",
               (e for e in entries if e.info.flag_bits & _ENCRYPTED))
    refuse_any("method", "The ZIP is packed with a method MyLaTeX can't read",
               (e for e in entries if e.info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                or e.info.flag_bits & _PATCH))
    if tree.clashes:
        raise _refuse("duplicate", "The ZIP holds names that Windows can't tell apart", tree.clashes)

    kept = [e for e, node in zip(entries, nodes) if not _is_left_out(e, node)]
    tops = {e.path.partition("/")[0] for e in kept}
    drop_top = len(tops) == 1 and all("/" in e.path for e in kept)
    placed = [(e, rel) for e in kept
              if (rel := (e.path.partition("/")[2] if drop_top else e.path).removesuffix("/"))]
    refuse_any("path_too_long", "The ZIP holds a path that is too long",
               (e for e, rel in placed if longest_base + 1 + _length(Path(rel)) > limits.path_chars),
               limits.path_chars)
    if longest_base > limits.folder_chars:
        raise _refuse("path_too_long", "The project's folder path is too long", limit=limits.folder_chars)
    refuse_any("path_too_long", "The ZIP holds a folder whose path is too long",
               (e for e, rel in placed if (folder := rel if e.is_folder else posixpath.dirname(rel))
                and longest_base + 1 + _length(Path(folder)) > limits.folder_chars), limits.folder_chars)
    refuse_any("damaged", "The ZIP is damaged", _damaged_entries(zf, entries))

    files = tuple(ZipFileEntry(e.info, rel) for e, rel in placed if not e.is_folder)
    total = sum(f.info.file_size for f in files)
    if free_bytes is not None and free_bytes < total + limits.spare_bytes:
        raise _refuse("disk_space", "Not enough disk space to unpack the ZIP", limit=total + limits.spare_bytes)
    folders: set[str] = set()
    for e, rel in placed:
        folder = rel if e.is_folder else posixpath.dirname(rel)
        while folder and folder not in folders:
            folders.add(folder)
            folder = posixpath.dirname(folder)
    return ZipPlan(files, tuple(sorted(folders)), total, any(_counts_as_tex(f.rel) for f in files),
                   next((rel for e, rel in placed if e.guessed and not rel.isascii()), None))


def _counts_as_tex(rel: str) -> bool:
    """Whether opening the folder would find it as a .tex file (`_tex_files` in roots.py)."""
    *above, name = rel.split("/")
    return name.lower().endswith(".tex") and len(above) <= MAX_DEPTH and not any(d.startswith(".") for d in above)
