"""ZIPs for the import tests, built in memory: `BAD` holds one per way an archive can be refused.

`build` writes the format by hand, so that every field can lie. Limits other than the ratio are lowered with `LOW`
instead of building gigabytes."""
import io
import random
import stat
import struct
import zipfile
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from studio.projects.zipcheck import ZipLimits

UTF8 = 0x800
STREAMED = 0x8
MiB = 1024 * 1024

# For the cases of the same names; every other field keeps its real value.
LOW = {
    "zip_too_large": ZipLimits(zip_bytes=1000),
    "total_too_large": ZipLimits(total_bytes=1000),
    "index_too_large": ZipLimits(index_bytes=200),
    "file_too_large": ZipLimits(file_bytes=1000),
    "too_many_entries": ZipLimits(entries=10),
    "too_many_with_implied_folders": ZipLimits(entries=10),
}


@dataclass(frozen=True)
class E:
    """One entry. `local` replaces fields in its local header only."""
    name: str | bytes
    data: bytes = b""
    flags: int | None = None  # None: UTF8 for a name that isn't ASCII
    method: int = 0
    mode: int = 0
    attr: int = 0
    extra: bytes = b""
    size: int | None = None
    packed_size: int | None = None
    offset: int | None = None
    local: dict = field(default_factory=dict)

    @property
    def raw(self) -> bytes:
        return self.name if isinstance(self.name, bytes) else self.name.encode("utf-8")

    @property
    def bits(self) -> int:
        if self.flags is not None:
            return self.flags
        return UTF8 if isinstance(self.name, str) and not self.name.isascii() else 0


def build(*entries: E, comment: bytes = b"", count: int | None = None, index_size: int | None = None,
          index_offset: int | None = None, before: bytes = b"") -> bytes:
    body, index = bytearray(before), bytearray()
    for e in entries:
        packed = e.data
        if e.method == 8:
            packer = zlib.compressobj(9, zlib.DEFLATED, -15)
            packed = packer.compress(e.data) + packer.flush()
        size = len(e.data) if e.size is None else e.size
        packed_size = len(packed) if e.packed_size is None else e.packed_size
        crc = zlib.crc32(e.data)
        offset = len(body) if e.offset is None else e.offset
        here = replace(e, **e.local)
        body += struct.pack("<4s5H3L2H", b"PK\3\4", 20, here.bits, here.method, 0, 0x21, crc,
                            packed_size, size, len(here.raw), 0) + here.raw + packed
        index += struct.pack("<4s6H3L5H2L", b"PK\1\2", 20, 20, e.bits, e.method, 0, 0x21, crc, packed_size, size,
                             len(e.raw), len(e.extra), 0, 0, 0, e.mode << 16 | e.attr, offset) + e.raw + e.extra
    n = len(entries) if count is None else count
    return bytes(body + index + struct.pack(
        "<4s4H2LH", b"PK\5\6", 0, 0, n, n, len(index) if index_size is None else index_size,
        len(body) if index_offset is None else index_offset, len(comment)) + comment)


def names(*all_names: str | bytes) -> bytes:
    return build(*(E(n) for n in all_names))


def ordinary(comment: bytes = b"") -> bytes:
    """As Python's zipfile writes it."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("main.tex", b"\\documentclass{article}\n" * 20)
        zf.writestr("figures/plot.png", b"\x89PNG" + bytes(50))
        zf.comment = comment
    return out.getvalue()


def streamed() -> bytes:
    """Written to something that can't seek: sizes come after the data, in data descriptors."""
    class Pipe(io.RawIOBase):
        def __init__(self):
            self.got = bytearray()

        def writable(self):
            return True

        def write(self, b):
            self.got += b
            return len(b)
    out = Pipe()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("main.tex", b"hello " * 20)
        zf.writestr("résumé.tex", b"x")
    return bytes(out.got)


def zip64(data: bytes) -> bytes:
    """`data` (without a comment) with ZIP64 end records, and the old record's fields set to their markers."""
    body, end = data[:-22], data[-22:]
    n, _, size, offset = struct.unpack("<2H2L", end[8:20])
    return (body + struct.pack("<4sQ2H2L4Q", b"PK\6\6", 44, 45, 45, 0, 0, n, n, size, offset)
            + struct.pack("<4sLQL", b"PK\6\7", 0, len(body), 1)
            + struct.pack("<4s4H2LH", b"PK\5\6", 0, 0, 0xFFFF, 0xFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0))


def unicode_path(raw: bytes, name: str, crc: int | None = None) -> bytes:
    """The extra field 0x7075, with which some tools add a UTF-8 name to an old-style one."""
    text = name.encode("utf-8")
    return struct.pack("<HHBL", 0x7075, 5 + len(text), 1, zlib.crc32(raw) if crc is None else crc) + text


def _patched(data: bytes, at: int, new: bytes) -> bytes:
    return data[:at] + new + data[at + len(new):]


def _two_end_records() -> bytes:
    """The last record ends the file, and so does an earlier one, whose comment holds the last one."""
    inner = names("other.tex")
    return build(E("main.tex"), comment=inner)


def _lying_zip64_locator() -> bytes:
    data = zip64(ordinary())
    return _patched(data, len(data) - 22 - 20 + 8, struct.pack("<Q", 0))


def _zip64_disagrees() -> bytes:
    data = zip64(ordinary())
    return data[:-22] + struct.pack("<4s4H2LH", b"PK\5\6", 0, 0, 1, 1, 0xFFFFFFFF, 0xFFFFFFFF, 0)


def _many_extra_fields() -> bytes:
    return build(E("main.tex", extra=struct.pack("<HH", 0x9999, 0) * 10_000))


def _bad(code: str, *each: str | bytes) -> dict[str, tuple[Callable[[], bytes], str]]:
    return {f"{code}:{n!r}": (lambda n=n: names("main.tex", n), code) for n in each}


LINK = stat.S_IFLNK | 0o777

BAD: dict[str, tuple[Callable[[], bytes], str]] = {
    **_bad("bad_path", "/etc/x", "C:/x", "C:x", "x:stream", "\\\\srv\\share\\x", "../x", "a/../../x", "..\\x",
           "a\\..\\..\\x", "a//b", "./x", "/", "", "a/..", "../", "c:\\x"),
    **_bad("bad_name", "aux.tex", "a/NUL", "com1.log", "a.tex:stream", "a?.tex", "a.", "a ", "dir /x", "a\0.tex",
           "main.tex\0/x", "a\x07.tex", "COM¹.tex", "lpt³", "conin$", "a/CONOUT$.txt", "aux/x.tex"),
    "bad_path_in_macosx": (lambda: names("main.tex", "__MACOSX/../../x"), "bad_path"),
    "bad_path_in_unicode_extra": (lambda: build(E("a.tex", extra=unicode_path(b"a.tex", "../a.tex"))), "bad_path"),
    "null_in_unicode_extra": (lambda: build(E("a.tex", extra=unicode_path(b"a.tex", "b\0.tex"))), "bad_name"),
    "symlink": (lambda: build(E("main.tex"), E("link", b"C:/", mode=LINK)), "link"),
    "symlink_then_file_inside": (lambda: build(E("link", b"..", mode=LINK), E("link/x")), "link"),
    "symlink_with_folder_name": (lambda: build(E("link/", mode=LINK)), "link"),
    "device": (lambda: build(E("dev", mode=stat.S_IFCHR | 0o666)), "link"),
    "folder_mode_on_a_file": (lambda: build(E("dir", mode=stat.S_IFDIR | 0o755)), "link"),
    "reparse_point": (lambda: build(E("junction/", attr=0x410)), "link"),
    "encrypted": (lambda: build(E("main.tex", b"x" * 20, flags=0x1)), "encrypted"),
    "strong_encryption": (lambda: build(E("main.tex", b"x" * 20, flags=0x41)), "encrypted"),
    "strong_encryption_bit_only": (lambda: build(E("main.tex", b"x" * 20, flags=0x40)), "encrypted"),
    "masked_headers": (lambda: build(E("main.tex", flags=0x2000)), "encrypted"),
    "bzip2": (lambda: build(E("main.tex", b"x", method=12)), "method"),
    "lzma": (lambda: build(E("main.tex", b"x", method=14)), "method"),
    "unknown_method": (lambda: build(E("main.tex", b"x", method=77)), "method"),
    "patched_data": (lambda: build(E("main.tex", b"x", flags=0x20)), "method"),
    "same_name_twice": (lambda: names("a.tex", "a.tex"), "duplicate"),
    "names_differ_in_case": (lambda: names("Fig.png", "fig.png"), "duplicate"),
    "folders_differ_in_case": (lambda: names("Dir/a", "dir/b"), "duplicate"),
    "file_used_as_folder": (lambda: names("a", "a/b"), "duplicate"),
    "file_used_as_folder_later": (lambda: names("a/b", "A"), "duplicate"),
    "same_folder_twice": (lambda: names("a/", "a\\"), "duplicate"),
    "same_name_by_separator": (lambda: names("a/b", "a\\b"), "duplicate"),
    "same_name_by_unicode_extra": (lambda: build(E("a.tex"), E("b.tex", extra=unicode_path(b"b.tex", "a.tex"))),
                                   "duplicate"),
    "ratio": (lambda: build(E("zeros.bin", bytes(11 * MiB), method=8)), "ratio"),
    "zip_too_large": (lambda: build(E("main.tex", bytes(1000))), "too_large"),
    "total_too_large": (lambda: build(E("a.tex", bytes(600)), E("b.tex", bytes(401))), "too_large"),
    "index_too_large": (lambda: build(E("a.tex", extra=b"\x99\x99\xc8\0" + bytes(200))), "too_large"),
    "file_too_large": (lambda: build(E("a.tex"), E("big.bin", bytes(1001))), "file_too_large"),
    "too_many_entries": (lambda: names(*(f"{n}.tex" for n in range(11))), "too_many"),
    "too_many_with_implied_folders": (lambda: names(*(f"{n}/a.tex" for n in range(6))), "too_many"),
    "path_too_long": (lambda: names("main.tex", "/".join(["d" * 99] * 3)), "path_too_long"),
    "endless_name": (lambda: names("main.tex", "a/" * 30_000 + "x"), "path_too_long"),
    "overlap": (lambda: build(E("a.tex", b"x" * 50), E("b.tex", offset=10)), "damaged"),
    "same_data_twice": (lambda: build(E("a.tex", b"x" * 50), E("b.tex", b"x" * 50, offset=0)), "damaged"),
    "data_runs_into_the_index": (lambda: build(E("a.tex", b"x" * 50, size=60, packed_size=60)), "damaged"),
    "offset_past_the_end": (lambda: build(E("a.tex", offset=0xFFFFFFF0)), "damaged"),
    "truncated": (lambda: ordinary()[:-30], "damaged"),
    "truncated_end_record": (lambda: ordinary()[:-1], "damaged"),
    "bytes_after_the_end": (lambda: ordinary() + b"\0\0", "damaged"),
    "index_larger_than_the_file": (lambda: build(E("a.tex"), index_size=1_000_000_000), "damaged"),
    "bytes_before_the_zip": (lambda: b"MZ" * 50 + ordinary(), "damaged"),
    "wrong_index_offset": (lambda: build(E("a.tex"), index_offset=0), "damaged"),
    "two_end_records": (_two_end_records, "damaged"),
    "end_record_mark_in_the_comment": (lambda: ordinary(b"see PK\5\6 " + b"." * 30), "damaged"),
    "more_entries_than_declared": (lambda: build(E("a.tex"), E("b.tex"), count=1), "damaged"),
    "fewer_entries_than_declared": (lambda: build(E("a.tex"), count=2), "damaged"),
    "zip64_locator_lies": (_lying_zip64_locator, "damaged"),
    "zip64_disagrees_with_the_old_record": (_zip64_disagrees, "damaged"),
    "invalid_utf8": (lambda: build(E(b"a\xff.tex", flags=UTF8)), "damaged"),
    "extra_field_runs_over": (lambda: build(E("a.tex", extra=b"\x75\x70\xff\xff")), "damaged"),
    "many_extra_fields": (_many_extra_fields, "damaged"),
    "local_name_differs": (lambda: build(E("a.tex", local={"name": "b.tex"})), "damaged"),
    "local_method_differs": (lambda: build(E("a.tex", local={"flags": 0, "method": 12})), "damaged"),
    "local_encrypted_only": (lambda: build(E("a.tex", local={"flags": 1})), "damaged"),
    "local_utf8_flag_differs": (lambda: build(E("é.tex", local={"flags": 0})), "damaged"),
    "stored_sizes_differ": (lambda: build(E("a.tex", b"x" * 50, size=40)), "damaged"),
    "folder_with_data": (lambda: build(E("a/", b"x" * 50)), "damaged"),
    "empty_file": (lambda: b"", "not_a_zip"),
    "pdf": (lambda: b"%PDF-1.7\n" + b"1 0 obj\n" * 100, "not_a_zip"),
    "random_bytes": (lambda: random.Random(8).randbytes(5000), "not_a_zip"),
}
