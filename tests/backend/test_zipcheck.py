import io
import struct
import time
import zipfile

import pytest
from zipcorpus import BAD, LOW, UTF8, E, build, names, ordinary, streamed, unicode_path, zip64

from studio.errors import ZipRefused
from studio.projects import zipcheck
from studio.projects.zipcheck import ZipLimits, check_zip, open_zip

BASE = len(r"C:\work\thesis")


def plan(data, longest_base=BASE, limits=ZipLimits(), **kw):
    with open_zip(io.BytesIO(data), limits) as zf:
        return check_zip(zf, longest_base, limits, **kw)


def refusal(data, *args, **kw):
    with pytest.raises(ZipRefused) as e:
        plan(data, *args, **kw)
    assert set(e.value.detail) == {"reason", "entries", "limit"}
    return e.value


def rels(data, **kw):
    return [f.rel for f in plan(data, **kw).files]


@pytest.mark.parametrize("case", BAD)
def test_corpus_refused(case):
    make, code = BAD[case]
    refused = refusal(make(), limits=LOW.get(case, ZipLimits()))
    assert (refused.code, refused.status) == ("zip_refused", 422)
    assert refused.detail["reason"] == code


@pytest.mark.parametrize("case, entries", [
    *((case, [eval(case.partition(":")[2])]) for case in BAD if case.startswith(("bad_path:", "bad_name:"))),
    ("bad_path_in_macosx", ["__MACOSX/../../x"]),
    ("bad_path_in_unicode_extra", ["../a.tex"]),
    ("symlink", ["link"]),
    ("symlink_then_file_inside", ["link"]),
    ("device", ["dev"]),
    ("reparse_point", ["junction/"]),
    ("encrypted", ["main.tex"]),
    ("bzip2", ["main.tex"]),
    ("same_name_twice", ["a.tex"]),
    ("names_differ_in_case", ["Fig.png", "fig.png"]),
    ("folders_differ_in_case", ["Dir/a", "dir/b"]),
    ("file_used_as_folder", ["a", "a/b"]),
    ("file_used_as_folder_later", ["a/b", "A"]),
    ("ratio", ["zeros.bin"]),
    ("file_too_large", ["big.bin"]),
    ("path_too_long", ["/".join(["d" * 99] * 3)]),
    ("overlap", ["a.tex", "b.tex"]),
    ("local_name_differs", ["a.tex"]),
    ("folder_with_data", ["a/"]),
    ("truncated", []),
    ("too_many_entries", []),
])
def test_offenders_named(case, entries):
    assert refusal(BAD[case][0](), limits=LOW.get(case, ZipLimits())).detail["entries"] == entries


def test_limit_and_message_tell_the_three_sizes_apart():
    found = {case: refusal(BAD[case][0](), limits=LOW[case])
             for case in ("zip_too_large", "total_too_large", "index_too_large")}
    assert [r.detail["limit"] for r in found.values()] == [1000, 1000, 200]
    assert len({r.message for r in found.values()}) == 3


@pytest.mark.parametrize("data, limits, longest_base, free_bytes", [
    (ordinary(), ZipLimits(zip_bytes=len(ordinary())), BASE, None),
    (build(E("a", bytes(600)), E("b", bytes(400))), ZipLimits(total_bytes=1000), BASE, None),
    (build(E("a", bytes(1000))), ZipLimits(file_bytes=1000), BASE, None),
    (names(*(f"{n}.tex" for n in range(10))), ZipLimits(entries=10), BASE, None),
    (names(*(f"{n}/a.tex" for n in range(5))), ZipLimits(entries=10), BASE, None),
    (names("a.tex", "b.tex"), ZipLimits(index_bytes=2 * (46 + 5)), BASE, None),
    (build(E("a", bytes(1000), method=8)), ZipLimits(ratio=1, ratio_from_bytes=1000), BASE, None),
    (names("n" * 200), ZipLimits(), 58, None),
    (build(E("a", bytes(1000))), ZipLimits(spare_bytes=24), BASE, 1024),
], ids=["zip", "total", "file", "entries", "implied_folders", "index", "ratio_size", "path", "disk"])
def test_just_under_each_limit_passes(data, limits, longest_base, free_bytes):
    assert plan(data, longest_base, limits, free_bytes=free_bytes).files


def test_ratio_itself_passes_and_just_over_it_does_not():
    limits = ZipLimits(ratio=200, ratio_from_bytes=1000)
    packed = plan(build(E("a", bytes(1000), method=8))).files[0].info.compress_size
    assert plan(build(E("a", bytes(1000), method=8, size=200 * packed)), limits=limits).files
    assert refusal(build(E("a", bytes(1000), method=8, size=200 * packed + 1)), limits=limits
                   ).detail == {"reason": "ratio", "entries": ["a"], "limit": 200}


def test_disk_space():
    data = build(E("a", bytes(1000)), E(".DS_Store", bytes(50)))
    limits = ZipLimits(spare_bytes=24)
    assert refusal(data, limits=limits, free_bytes=1023).detail == {
        "reason": "disk_space", "entries": [], "limit": 1024}
    assert plan(data, limits=limits, free_bytes=1024).total_bytes == 1000


def test_default_limits():
    limits = ZipLimits()
    assert (limits.zip_bytes, limits.file_bytes, limits.total_bytes) == (512 << 20, 512 << 20, 2 << 30)
    assert (limits.entries, limits.ratio, limits.ratio_from_bytes) == (20_000, 200, 10 << 20)
    assert (limits.spare_bytes, limits.index_bytes, limits.path_chars) == (100 << 20, 64 << 20, 259)
    assert limits.folder_chars == 247


@pytest.mark.parametrize("data", [build(E("a"), count=20_001), zip64(build(E("a"), count=20_001))],
                         ids=["classic", "zip64"])
def test_entry_count_is_refused_before_the_index_is_read(monkeypatch, data):
    monkeypatch.setattr(zipcheck.zipfile, "ZipFile", lambda *a, **k: pytest.fail("the index was read"))
    refused = refusal(data)
    assert (refused.detail["reason"], refused.detail["limit"]) == ("too_many", 20_000)


@pytest.mark.parametrize("case", ["more_entries_than_declared", "fewer_entries_than_declared", "many_extra_fields",
                                  "index_too_large", "index_larger_than_the_file", "zip64_locator_lies",
                                  "two_end_records", "bytes_before_the_zip"])
def test_a_lying_index_never_reaches_zipfile(monkeypatch, case):
    data = BAD[case][0]()
    monkeypatch.setattr(zipcheck.zipfile, "ZipFile", lambda *a, **k: pytest.fail("the index was read"))
    refusal(data, limits=LOW.get(case, ZipLimits()))


def test_folders_have_a_shorter_limit():
    """Without long paths Windows makes no folder over 247 characters, though it makes files up to 259."""
    refused_folder = {"reason": "path_too_long", "limit": 247}
    implied, own = names("a.tex", "d" * 100 + "/b"), names("a.tex", "d" * 100 + "/")
    for data, entry in ((implied, "d" * 100 + "/b"), (own, "d" * 100 + "/")):
        assert plan(data, 247 - 101).folders == ("d" * 100,)
        assert refusal(data, 247 - 100).detail == {**refused_folder, "entries": [entry]}
    assert plan(names("d" * 100 + "/b"), 247 - 100).files  # that folder is dropped
    assert plan(names("a.tex"), 247).files
    assert refusal(names("a.tex"), 248).detail == {**refused_folder, "entries": []}  # the project's own folder


def test_longest_base_decides_path_length():
    data = names("figures/" + "n" * 192)  # its one folder is dropped: 192 characters stay
    assert plan(data, 259 - 193).files
    refused = refusal(data, 259 - 192)
    assert refused.detail == {"reason": "path_too_long", "entries": ["figures/" + "n" * 192], "limit": 259}
    # Windows counts UTF-16 units: this character is two
    wide = names("\U0001F4C8" * 50)
    assert plan(wide, 259 - 101).files
    assert refusal(wide, 259 - 100).detail["reason"] == "path_too_long"


def test_left_out_entries_have_no_path_length():
    assert rels(names("a.tex", "__MACOSX/" + "n" * 240)) == ["a.tex"]


@pytest.mark.parametrize("data", [
    ordinary(), ordinary(b"exported by a tool"), ordinary(b"c" * 65_535), streamed(), zip64(ordinary()),
], ids=["plain", "comment", "longest_comment", "data_descriptors", "zip64"])
def test_ordinary_archives_pass(data):
    with open_zip(io.BytesIO(data)) as zf:
        got = check_zip(zf, BASE)
        assert got.has_tex and got.guessed_name is None and got.total_bytes == sum(f.info.file_size for f in got.files)
        assert all(len(zf.read(f.info)) == f.info.file_size for f in got.files)


def test_local_header_differences_of_ordinary_tools_pass():
    data = build(E("a.tex", b"x", flags=UTF8, local={"flags": 0}),  # the flag means nothing for an ASCII name
                 E("b.tex", b"xyz", local={"flags": 0x8, "size": 0, "packed_size": 0}),
                 E("c/", mode=0o100755, attr=0x4000))
    with open_zip(io.BytesIO(data)) as zf:
        got = check_zip(zf, BASE)
        assert [zf.read(f.info) for f in got.files] == [b"x", b"xyz"]


def test_a_zip_inside_the_zip_is_only_a_file():
    assert rels(build(E("main.tex"), E("old.zip", ordinary()))) == ["main.tex", "old.zip"]


def test_an_empty_zip_has_nothing_in_it():
    got = plan(build())
    assert (got.files, got.folders, got.has_tex) == ((), (), False)


@pytest.mark.parametrize("entries, files, folders", [
    (["thesis/", "thesis/main.tex", "thesis/ch/one.tex"], ["main.tex", "ch/one.tex"], ["ch"]),
    (["thesis/inner/main.tex"], ["inner/main.tex"], ["inner"]),  # one level only
    (["thesis/main.tex", "__MACOSX/thesis/._main.tex", ".DS_Store"], ["main.tex"], []),
    (["thesis/main.tex", "notes.txt"], ["thesis/main.tex", "notes.txt"], ["thesis"]),
    (["thesis/main.tex", "empty/"], ["thesis/main.tex"], ["empty", "thesis"]),
    (["thesis/main.tex"], ["main.tex"], []),
    (["main.tex"], ["main.tex"], []),
])
def test_single_top_folder_dropped(entries, files, folders):
    got = plan(names(*entries))
    assert [f.rel for f in got.files] == files
    assert list(got.folders) == folders


def test_folders_come_with_the_ones_above_them_first():
    got = plan(names("a/b/c/x.tex", "a/empty/", "a-b/y.tex", "z.tex"))
    assert list(got.folders) == ["a", "a-b", "a/b", "a/b/c", "a/empty"]


def test_extras_left_out():
    kept = [".latexmkrc", ".gitignore", "figures/a.png", "main.tex", "thumbs.db.tex"]
    got = plan(build(*(E(n, b"1") for n in kept), E("__MACOSX/._main.tex", b"12"), E("sub/__MACOSX/__macosx", b"12"),
                     E(".DS_Store", b"12"), E("figures/.DS_Store", b"12"), E("figures/Thumbs.db", b"12")))
    assert [f.rel for f in got.files] == kept
    assert list(got.folders) == ["figures"]
    assert got.total_bytes == len(kept)


@pytest.mark.parametrize("entry, rel, guessed", [
    (E("résumé.tex"), "résumé.tex", None),
    (E("résumé.tex".encode()), "résumé.tex", None),
    (E(b"r\x82sum\x82.tex"), "résumé.tex", "résumé.tex"),
    (E(b"r\x82s.tex", extra=unicode_path(b"r\x82s.tex", "图.tex")), "图.tex", None),
    (E(b"r\x82s.tex", extra=unicode_path(b"r\x82s.tex", "图.tex", crc=1)), "rés.tex", "rés.tex"),
    (E(b"plain.tex"), "plain.tex", None),
], ids=["flagged", "unflagged_utf8", "cp437", "unicode_extra", "stale_unicode_extra", "ascii"])
def test_names(entry, rel, guessed):
    data = build(entry, E("z.txt"))
    got = plan(data)
    assert ([f.rel for f in got.files], got.guessed_name) == ([rel, "z.txt"], guessed)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        assert zf.read(zf.infolist()[0]) == b""  # Python can read what was judged


def test_backslash_separators_are_folders():
    got = plan(names("a\\b.tex", "c\\", "d.tex"))
    assert [f.rel for f in got.files] == ["a/b.tex", "d.tex"]
    assert list(got.folders) == ["a", "c"]


def test_at_most_ten_names_listed():
    assert refusal(names(*(f"{n}?.tex" for n in range(30)))).detail["entries"] == [f"{n}?.tex" for n in range(10)]


def test_first_broken_rule_is_the_one_reported():
    data = build(E("aux.tex", mode=0o120777), E("../x", flags=1), E("a.tex", method=12))
    assert refusal(data).detail == {"reason": "bad_path", "entries": ["../x"], "limit": None}


@pytest.mark.parametrize("name, has_tex", [
    ("a/B.TEX", True), ("notes.txt", False), ("__MACOSX/main.tex", False), (".git/main.tex", False), ("x.tex/", False)])
def test_has_tex_as_open_folder_sees_it(name, has_tex):
    assert plan(names(name, "readme.md")).has_tex is has_tex


def _deep(n):
    """20,000 long names that share no more than they must, and go as deep as a name may."""
    return "/".join(["a"] * 380) + f"/{n}"


@pytest.mark.parametrize("name", [
    lambda n: f"{n:05}" + "/a" * 380,  # new folders all the way down
    _deep,
    lambda n: "/".join("".join(c.upper() if n >> i & 1 else c for i, c in enumerate("abcdefghijklmno"))
                       for _ in range(47)) + f"/{n}",
    lambda n: "a" * 700 + str(n),
    lambda n: "a/" * 1500 + str(n),
], ids=["wide", "deep", "respelled", "long", "endless"])
def test_hostile_names_are_judged_quickly(name):
    data = names(*(name(n) for n in range(19_000)))
    start = time.perf_counter()
    refusal(data)
    assert time.perf_counter() - start < 20  # a second or two; quadratic work would take minutes


def test_hostile_extra_fields_are_judged_quickly():
    data = build(*(E(f"{n}.tex", extra=struct.pack("<HH", 0x9999, 0) * 16_000) for n in range(500)))
    start = time.perf_counter()
    assert refusal(data).detail["reason"] == "damaged"
    assert time.perf_counter() - start < 5
