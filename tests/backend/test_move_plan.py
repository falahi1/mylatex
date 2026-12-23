"""Planning a file move (spec 3.2 to 3.5, 5.2): what moves, clashes, blocks, path updates and the token."""
import _winapi
import ctypes
from pathlib import Path

import pytest

from studio.agent.changes import Change, _insert, _line_hits, _line_span
from studio.analysis.refs import apply_edits
from studio.errors import FileLocked, InvalidRequest, NotFound, PathOutsideProject
from studio.files import move
from studio.files.atomic import SIDE_NAME_LENGTH, TMP_SUFFIX, hash_bytes, side_name
from studio.files.drafts import Draft, _file, write_draft
from studio.files.move import MAX_FULL_PATH, Block, Clash, Item, plan_move
from studio.files.save import read_text
from studio.projects.profiles import add_main_file
from studio.projects.registry import open_project

MAIN = "\\documentclass{article}\n\\begin{document}\n\\includegraphics{plot}\nText\n\\end{document}\n"


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "thesis"
    (folder / "figures").mkdir(parents=True)
    (folder / "main.tex").write_bytes(MAIN.encode())
    (folder / "plot.png").write_bytes(b"new plot")
    return folder


@pytest.fixture
def plan(conn, paths, root):
    project = open_project(conn, paths, root)

    def run(*items, on_clash=None, **kwargs):
        return plan_move(conn, paths, project, [Item(*i) for i in items], on_clash or {}, **kwargs)
    run.project = project
    return run


def put(root: Path, rel: str, data: bytes = b"x") -> None:
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_bytes(data)


def short_name(path: Path) -> str:
    """The file's 8.3 name; skips the test where the drive makes none."""
    buffer = ctypes.create_unicode_buffer(1024)
    ctypes.windll.kernel32.GetShortPathNameW(str(path), buffer, len(buffer))
    name = Path(buffer.value).name
    if "~" not in name:
        pytest.skip("this drive makes no 8.3 short names")
    return name


def draft(paths, project, rel):
    write_draft(paths, project.id, Draft(rel, "unsaved", None, "utf-8", "lf", "2026-12-23T00:00:00+00:00"))


def agent_change(conn, project, rel, text, after, before="old\n"):
    """A pending change whose block is the one copy of `after` in `text`."""
    at, = _line_hits(text, after)
    first, last = _line_span(text, at, len(after))
    _insert(conn, Change(f"c-{rel}-{at}", project.id, rel, "s", "Agent", "blue", "tidy", "2026-12-23T00:00:00+00:00",
                         before, after, first, last, 1, 0, "pending"))


# ---- What moves -------------------------------------------------------------------------------

def test_items_inside_a_selected_folder_are_dropped(plan, root):
    put(root, "ch/deep/one.tex")
    p = plan(("ch/deep/one.tex", "figures/one.tex"), ("CH", "figures/ch"), ("ch/deep", "figures/deep"),
             ("ch", "figures/ch"))
    assert p.items == (Item("ch", "figures/ch"),)


def test_a_folder_whose_name_only_starts_the_same_is_not_inside(plan, root):
    put(root, "ch/a.tex")
    put(root, "ch2/b.tex")
    assert len(plan(("ch", "figures/ch"), ("ch2/b.tex", "figures/b.tex")).items) == 2


def test_item_already_there_is_dropped(plan):
    p = plan(("plot.png", "plot.png"))
    assert (p.items, p.clashes, p.blocked, p.paths.edits, p.hashes) == ((), (), (), (), {})
    assert p.token


def test_same_source_twice(plan, root):
    put(root, "ch/one.tex")
    assert plan(("ch", "figures/ch"), ("CH", "Figures/ch")).items == (Item("ch", "figures/ch"),)
    for again in ("plot.png", "PLOT.png"):
        with pytest.raises(InvalidRequest):
            plan(("plot.png", "figures/a.png"), (again, "figures/b.png"))


def test_short_names_mean_the_same_file(plan, conn, root):
    put(root, "averylongname.tex", b"\\relax")
    put(root, "averylongfolder/one.tex")
    put(root, "figures/averylongmain.tex")
    add_main_file(conn, plan.project.id, "figures/averylongmain.tex")
    file, folder = short_name(root / "averylongname.tex"), short_name(root / "averylongfolder")
    long = Item("averylongname.tex", "figures/averylongname.tex")
    assert plan((file, long.dst), (long.src, long.dst)).items == (long,)
    assert plan((f"{folder}/one.tex", "figures/one.tex"), ("averylongfolder", "figures/f")).items == (
        Item("averylongfolder", "figures/f"),)
    assert plan((long.src, file)).items == ()  # its own other name
    with pytest.raises(InvalidRequest):
        plan(("averylongfolder", f"{folder}/x"))
    main = short_name(root / "figures/averylongmain.tex")
    clash, = plan(("plot.png", f"figures/{main}")).clashes
    assert clash.dst == "figures/averylongmain.tex" and not clash.can_replace


def test_items_must_share_one_destination_folder(plan, root):
    put(root, "other/x.png")
    with pytest.raises(InvalidRequest):
        plan(("plot.png", "figures/plot.png"), ("main.tex", "other/main.tex"))
    assert len(plan(("plot.png", "figures/plot.png"), ("main.tex", "Figures/main.tex")).items) == 2


@pytest.mark.parametrize("dst", ["ch/ch", "ch/deep/ch", "CH/ch", "Ch/Deep/x", "ch/missing/ch"])
def test_folder_into_itself_refused(plan, root, dst):
    put(root, "ch/deep/one.tex")
    with pytest.raises(InvalidRequest):
        plan(("ch", dst))


@pytest.mark.parametrize("src, dst, error", [
    ("gone.tex", "figures/gone.tex", NotFound), ("plot.png", "nowhere/plot.png", NotFound),
    ("plot.png", "main.tex/plot.png", NotFound),
    ("../x.tex", "x.tex", PathOutsideProject), ("plot.png", "../plot.png", PathOutsideProject),
    ("C:/x.tex", "x.tex", PathOutsideProject), ("//server/share/x", "x", PathOutsideProject),
    ("plot.png", "figures/CON.png", PathOutsideProject), (".", "figures/x", PathOutsideProject),
])
def test_bad_paths_refused(plan, src, dst, error):
    with pytest.raises(error):
        plan((src, dst))


def test_paths_take_the_case_on_disk_and_the_new_name_as_asked(plan):
    assert plan(("PLOT.PNG", "FIGURES\\Plot.png")).items == (Item("plot.png", "figures/Plot.png"),)


def test_case_only_rename_is_not_a_clash(plan, conn, paths, root):
    put(root, "ch/one.tex")
    draft(paths, plan.project, "plot.png")
    draft(paths, plan.project, "ch/one.tex")
    for src, dst in (("plot.png", "Plot.png"), ("ch", "CH")):
        p = plan((src, dst))
        assert (p.items, p.clashes, p.replaced) == ((Item(src, dst),), (), frozenset())


# ---- Clashes ----------------------------------------------------------------------------------

def test_clash_file(plan, root):
    put(root, "figures/plot.png", b"old plot")
    item = ("plot.png", "figures/plot.png")
    p = plan(item)
    assert p.clashes == (Clash("plot.png", "figures/plot.png", True, None),)
    assert (p.items, p.paths.edits, p.hashes) == ((), (), {})  # not planned until the user chooses

    p = plan(item, on_clash={"Plot.png": "replace"})
    assert (p.items, p.clashes, p.replaced) == ((Item(*item),), (), {"figures/plot.png"})
    assert p.hashes == {"figures/plot.png": hash_bytes(b"old plot"), "main.tex": hash_bytes(MAIN.encode())}

    p = plan(item, on_clash={"plot.png": "keep_both"})
    assert (p.items, p.clashes) == ((Item("plot.png", "figures/plot (2).png"),), ())
    assert [e.new_name for e in p.paths.edits] == ["figures/plot (2)"]

    p = plan(item, on_clash={"plot.png": "skip"})
    assert (p.items, p.clashes, p.replaced, p.paths.edits) == ((), (), frozenset(), ())


def test_replaced_file_keeps_its_name_on_disk(plan, root):
    put(root, "figures/PLOT.png")
    p = plan(("plot.png", "figures/plot.png"), on_clash={"plot.png": "replace"})
    assert p.replaced == {"figures/PLOT.png"} == set(p.hashes) - {"main.tex"}


@pytest.mark.parametrize("src, make", [("ch", "figures/ch/x.tex"), ("ch", "figures/ch"), ("plot", "figures/plot/x")])
def test_clash_folder_and_mixed_cannot_replace(plan, root, src, make):
    put(root, "ch/one.tex")
    put(root, "plot")
    put(root, make)
    item = (src, f"figures/{src}")
    clash, = plan(item).clashes
    assert not clash.can_replace and "folder" in clash.why_not.lower()
    with pytest.raises(InvalidRequest):
        plan(item, on_clash={src: "replace"})
    assert plan(item, on_clash={src: "keep_both"}).items == (Item(src, f"figures/{src} (2)"),)


@pytest.mark.parametrize("taken_by", ["figures/v1.2/x.tex", "figures/v1.2"])
def test_keep_both_numbers_a_folder_after_its_whole_name(plan, root, taken_by):
    put(root, "v1.2/one.tex")
    put(root, taken_by)
    assert plan(("v1.2", "figures/v1.2"), on_clash={"v1.2": "keep_both"}).items == (Item("v1.2", "figures/v1.2 (2)"),)


def test_keep_both_numbers_a_file_before_its_extension_also_when_a_folder_has_the_name(plan, root):
    put(root, "figures/plot.png/x")
    p = plan(("plot.png", "figures/plot.png"), on_clash={"plot.png": "keep_both"})
    assert p.items == (Item("plot.png", "figures/plot (2).png"),)


def test_a_link_at_the_destination_cannot_be_replaced(plan, root, tmp_path):
    (tmp_path / "gone").mkdir()
    _winapi.CreateJunction(str(tmp_path / "gone"), str(root / "figures/plot.png"))
    (tmp_path / "gone").rmdir()  # a link to nothing is still in the way
    clash, = plan(("plot.png", "figures/plot.png")).clashes
    assert not clash.can_replace and "link" in clash.why_not


def test_two_items_with_the_same_name_clash(plan, root):
    put(root, "a/x.png")
    put(root, "b/x.png")
    items = ("a/x.png", "figures/x.png"), ("b/x.png", "figures/x.png")
    p = plan(*items)
    assert p.items == (Item(*items[0]),)
    assert [(c.src, c.can_replace) for c in p.clashes] == [("b/x.png", False)]
    with pytest.raises(InvalidRequest):
        plan(*items, on_clash={"b/x.png": "replace"})
    put(root, "figures/x.png")
    p = plan(*items, on_clash={"a/x.png": "keep_both", "b/x.png": "keep_both"})
    assert [i.dst for i in p.items] == ["figures/x (2).png", "figures/x (3).png"]
    p = plan(*items, on_clash={"a/x.png": "skip", "b/x.png": "replace"})  # the first no longer wants the name
    assert (p.items, p.replaced) == ((Item(*items[1]),), {"figures/x.png"})


def test_keep_both_avoids_names_that_are_wanted_or_have_a_draft(plan, paths, root):
    put(root, "figures/plot.png")
    put(root, "plot (2).png")
    draft(paths, plan.project, "figures/plot (3).png")
    p = plan(("plot.png", "figures/plot.png"), ("plot (2).png", "figures/plot (2).png"),
             on_clash={"plot.png": "keep_both"})
    assert [i.dst for i in p.items] == ["figures/plot (4).png", "figures/plot (2).png"]
    assert p.clashes == ()


def test_keep_both_that_ends_at_the_items_own_name_moves_nothing(plan, root):
    put(root, "a.png")
    put(root, "a (2).png")
    p = plan(("a (2).png", "a.png"), on_clash={"a (2).png": "keep_both"})
    assert (p.items, p.clashes, p.blocked, p.paths.edits) == ((), (), (), ())


def test_cannot_replace(plan, conn, paths, root, monkeypatch):
    names = {"main2.tex": "main file", "open.tex": "unsaved edits", "draft.tex": "earlier session",
             "agent.tex": "agent", "cloud.png": "OneDrive"}
    for name in names:
        put(root, name)
        put(root, f"figures/{name}", b"text\n")
    add_main_file(conn, plan.project.id, "figures/main2.tex")
    draft(paths, plan.project, "figures/draft.tex")
    agent_change(conn, plan.project, "figures/agent.tex", "text\n", "text\n")
    monkeypatch.setattr(move, "is_cloud_only", lambda p: p.name == "cloud.png")
    for name, reason in names.items():
        clash, = plan((name, f"figures/{name}"), unsaved=frozenset({"Figures/open.tex"})).clashes
        assert not clash.can_replace and reason in clash.why_not, name


def test_cannot_replace_without_a_recycle_bin(plan, root, monkeypatch):
    for name in ("plot.png", "one.tex"):
        put(root, name)
        put(root, f"figures/{name}")
    monkeypatch.setattr(move, "_drive_type", lambda path: 4)  # a network drive
    clash, = plan(("plot.png", "figures/plot.png")).clashes
    assert not clash.can_replace and "Recycle Bin" in clash.why_not
    with pytest.raises(InvalidRequest):
        plan(("plot.png", "figures/plot.png"), on_clash={"plot.png": "replace"})
    clash, = plan(("one.tex", "figures/one.tex")).clashes  # its text goes to History
    assert clash.can_replace


def test_an_item_that_moves_too_is_not_replaced(plan, root):
    put(root, "a.png")
    put(root, "b.png")
    clash, = plan(("a.png", "b.png"), ("b.png", "c.png")).clashes
    assert clash.src == "a.png" and not clash.can_replace


def test_leftover_draft_at_destination_is_a_clash(plan, paths, root):
    draft(paths, plan.project, "figures/plot.png")
    draft(paths, plan.project, "figures/ch/one.tex")
    put(root, "ch/two.tex")
    for name in ("plot.png", "ch"):
        clash, = plan((name, f"figures/{name}")).clashes
        assert not clash.can_replace and "unsaved work" in clash.why_not
    assert plan(("ch", "figures/ch"), on_clash={"ch": "keep_both"}).items == (Item("ch", "figures/ch (2)"),)


@pytest.mark.parametrize("there", [False, True], ids=["file is gone", "file is there"])
def test_damaged_draft_at_destination_is_a_clash(plan, paths, root, there):
    put(root, "ch/deep/one.tex")
    for name in ("figures/plot.png", "figures/ch/deep/one.tex"):
        put(paths.drafts, _file(paths, plan.project.id, name).relative_to(paths.drafts).as_posix(), b"{damaged")
    if there:
        put(root, "figures/plot.png")
    for name in ("plot.png", "ch"):
        clash, = plan((name, f"figures/{name}")).clashes
        assert not clash.can_replace and "unsaved work" in clash.why_not
        with pytest.raises(InvalidRequest):
            plan((name, f"figures/{name}"), on_clash={name: "replace"})
    assert plan(("ch", "figures/ch"), on_clash={"ch": "keep_both"}).items == (Item("ch", "figures/ch (2)"),)


@pytest.mark.parametrize("rel, whose", [("main.tex", "main.tex"), ("deleted.tex", "a file in this project")])
def test_locked_draft_stops_the_plan(plan, paths, share_lock, rel, whose):
    draft(paths, plan.project, rel)
    lock, _ = share_lock
    lock(_file(paths, plan.project.id, rel))
    with pytest.raises(FileLocked) as e:
        plan(("plot.png", "figures/plot.png"))
    assert e.value.message == f"The unsaved work of {whose} is locked by another program"
    assert e.value.detail == {"reason": "locked", **({"path": rel} if whose == rel else {})}


def test_unsaved_text_of_a_deleted_file_at_destination_is_a_clash(plan):
    clash, = plan(("plot.png", "figures/plot.png"), unsaved=frozenset({"figures/plot.png"})).clashes
    assert not clash.can_replace


# ---- Blocks -----------------------------------------------------------------------------------

def test_names_beside_a_file_must_fit(plan, root, monkeypatch):
    """A replaced file is set aside, and an edit is written, under a name of 24 characters beside the file."""
    assert len(side_name(".studio-old")) == len(side_name(TMP_SUFFIX)) == SIDE_NAME_LENGTH
    folder = "figures/" + "d" * 40
    put(root, f"{folder}/p.png", b"old")
    put(root, "p.png")
    put(root, "a.tex", b"\\documentclass{article}\\addbibresource{refs.bib}\\begin{document}\\end{document}")
    put(root, "refs.bib")
    limit = len(str(root / folder)) + 1 + SIDE_NAME_LENGTH
    replaced = ("p.png", f"{folder}/p.png"), {"p.png": "replace"}
    monkeypatch.setattr(move, "MAX_FULL_PATH", limit)
    assert plan(replaced[0], on_clash=replaced[1]).blocked == ()
    assert plan(("a.tex", f"{folder}/a.tex")).blocked == ()
    monkeypatch.setattr(move, "MAX_FULL_PATH", limit - 1)
    assert plan(replaced[0], on_clash=replaced[1]).blocked == (Block("path_too_long", f"{folder}/p.png", False),)
    p = plan(("a.tex", f"{folder}/a.tex"))
    assert p.blocked == (Block("path_too_long", "a.tex", True),) and "a.tex" in {e.path for e in p.paths.edits}


def test_unsaved_moved_file_blocks(plan, root):
    put(root, "ch/deep/one.tex")
    p = plan(("ch", "figures/ch"), unsaved=frozenset({"CH/deep/one.tex", "main.tex"}))
    assert p.blocked == (Block("unsaved", "CH/deep/one.tex", False),)
    p = plan(("main.tex", "figures/main.tex"), unsaved=frozenset({"main.tex"}))
    assert p.blocked == (Block("unsaved", "main.tex", False),)  # not a second time for its edits


def test_unsaved_or_drafted_file_to_edit_blocks_updates_only(plan, paths):
    item = ("plot.png", "figures/plot.png")
    blocked = (Block("unsaved", "main.tex", True),)
    assert plan(item).blocked == ()
    assert plan(item, unsaved=frozenset({"MAIN.tex"})).blocked == blocked
    draft(paths, plan.project, "main.tex")
    assert plan(item).blocked == blocked


def test_leftover_draft_of_moved_file_does_not_block(plan, paths, root):
    put(root, "one.tex")
    draft(paths, plan.project, "one.tex")
    assert plan(("one.tex", "figures/one.tex")).blocked == ()


def test_agent_change_over_an_edited_line_blocks_updates_only(plan, conn):
    agent_change(conn, plan.project, "main.tex", MAIN, "\\includegraphics{plot}\nText\n")
    assert plan(("plot.png", "figures/plot.png")).blocked == (Block("agent_change", "main.tex", True),)


def test_agent_change_elsewhere_in_the_file_does_not_block(plan, conn):
    agent_change(conn, plan.project, "main.tex", MAIN, "Text\n")  # below the edit, so it shifts
    agent_change(conn, plan.project, "main.tex", MAIN, "\\begin{document}\n")
    assert plan(("plot.png", "figures/plot.png")).blocked == ()


def test_agent_change_that_an_edit_makes_ambiguous_blocks_updates_only(plan, conn, root):
    """The edited line becomes the same as the agent's, after which Undo could not tell which is the agent's."""
    text = MAIN.replace("Text\n", "\\includegraphics{figures/plot}\n")
    put(root, "main.tex", text.encode())
    agent_change(conn, plan.project, "main.tex", text, "\\includegraphics{figures/plot}\n")
    p = plan(("plot.png", "figures/plot.png"))
    assert p.paths.edits and p.blocked == (Block("agent_change", "main.tex", True),)


def test_read_only_file_to_edit_blocks_updates_only(plan, root):
    (root / "main.tex").chmod(0o444)
    try:
        assert plan(("plot.png", "figures/plot.png")).blocked == (Block("read_only", "main.tex", True),)
    finally:
        (root / "main.tex").chmod(0o666)


def test_silent_window_and_build_block(plan):
    p = plan(("plot.png", "figures/plot.png"), silent=True, building=True)
    assert set(p.blocked) == {Block("window_silent", None, False), Block("build", None, False)}


def test_path_limit(plan, root):
    folder = "d" * 40
    (root / folder).mkdir()
    base = len(str(root.resolve() / folder / "ch")) + 1
    fits = "a" * (MAX_FULL_PATH - base - 4) + ".tex"
    put(root, f"ch/{fits}")
    assert plan(("ch", f"{folder}/ch")).blocked == ()
    (root / "ch" / fits).rename(root / "ch" / f"a{fits}")
    assert plan(("ch", f"{folder}/ch")).blocked == (Block("path_too_long", f"ch/a{fits}", False),)


def test_already_too_long_path_that_gets_shorter_passes(plan, root, monkeypatch):
    put(root, "chapters/one.tex")
    monkeypatch.setattr(move, "MAX_FULL_PATH", 10)
    assert plan(("chapters/one.tex", "one.tex")).blocked == ()
    assert plan(("chapters", "chapter-files")).blocked == (Block("path_too_long", "chapters/one.tex", False),)


def test_links_blocked(plan, root, tmp_path):
    outside = tmp_path / "outside"
    put(outside, "x.png")
    _winapi.CreateJunction(str(outside), str(root / "link"))
    assert plan(("link", "figures/link")).blocked == (Block("link", "link", False),)
    assert plan(("link/x.png", "figures/x.png")).blocked == (Block("link", "link/x.png", False),)
    p = plan(("plot.png", "link/plot.png"), ("main.tex", "link/main.tex"))
    assert (p.items, p.blocked) == ((), (Block("link", "link", False),))


def test_a_folder_holding_a_link_is_blocked(plan, root, tmp_path):
    put(tmp_path / "outside", "plot.png")
    inside = ("ch/.git/link", "ch/deep/er/link", "ch/link")
    for link in (*inside, "elsewhere"):
        (root / link).parent.mkdir(parents=True, exist_ok=True)
        _winapi.CreateJunction(str(tmp_path / "outside"), str(root / link))
    put(root, "ch/a.png")
    blocked = tuple(Block("link", link, False) for link in inside)
    assert plan(("ch", "figures/ch")).blocked == blocked
    assert plan(("ch", "figures/ch"), ("ch/link", "figures/link")).blocked == blocked  # each is named once
    assert plan(("ch/a.png", "figures/a.png")).blocked == ()


# ---- Reading the project ----------------------------------------------------------------------

def test_edits_fit_the_text_read_text_gives(plan, root):
    """A BOM and CRLF line ends: the offsets are those of the text without them."""
    put(root, "main.tex", b"\xef\xbb\xbf" + MAIN.replace("\n", "\r\n").encode())
    p = plan(("plot.png", "figures/plot.png"))
    text = read_text(root, "main.tex").content
    assert apply_edits(text, list(p.paths.edits)) == MAIN.replace("{plot}", "{figures/plot}")
    assert p.hashes == {"main.tex": hash_bytes((root / "main.tex").read_bytes())}


def test_detected_main_files_count(plan, root):
    r"""A chapter compiled on its own finds its image beside itself; it is not one of the project's main files."""
    put(root, "part/solo.tex", MAIN.encode())
    put(root, "part/plot.png")
    p = plan(("part/plot.png", "figures/plot.png"))
    assert [(e.path, e.new_name) for e in p.paths.edits] == [("part/solo.tex", "../figures/plot")]


def test_cloud_only_tex_is_not_read(plan, root, monkeypatch):
    put(root, "cloud.tex", MAIN.encode())
    put(root, "cloud.png")
    monkeypatch.setattr(move, "is_cloud_only", lambda p: p.name.startswith("cloud"))
    import builtins
    real_read, real_open = Path.read_bytes, builtins.open

    def refuse(name):
        assert "cloud" not in Path(str(name)).name, "a cloud-only file was opened"

    monkeypatch.setattr(Path, "read_bytes", lambda self: (refuse(self), real_read(self))[1])
    monkeypatch.setattr(builtins, "open", lambda f, *a, **k: (refuse(f), real_open(f, *a, **k))[1])
    p = plan(("plot.png", "figures/plot.png"))
    assert p.cloud_only == ("cloud.tex",)
    assert [e.path for e in p.paths.edits] == ["main.tex"]
    assert plan(("cloud.tex", "figures/cloud.tex")).cloud_only == ("cloud.tex",)


def test_unreadable_or_binary_tex_is_skipped(plan, root, share_lock, monkeypatch):
    monkeypatch.setattr("studio.files.save.RETRY_DELAYS_S", ())
    monkeypatch.setattr("studio.files.save.MAX_TEXT_BYTES", 1000)
    monkeypatch.setattr(move, "is_cloud_only", lambda p: p.name == "cloud.tex")
    token = plan(("plot.png", "figures/plot.png")).token
    line = b"\\includegraphics{plot}"
    put(root, "binary.tex", b"\x00\x01" + line)
    put(root, "binary.cls", b"\x00")
    put(root, "large.sty", line + b"%" * 1000)
    put(root, "locked.tex", line)
    put(root, "cloud.tex", line)
    put(root, "binary.png", b"\x00")  # not searched for paths, so not missed either
    share_lock[0](root / "locked.tex")
    p = plan(("plot.png", "figures/plot.png"))
    assert [e.path for e in p.paths.edits] == ["main.tex"]
    assert p.unread == ("binary.cls", "binary.tex", "large.sty", "locked.tex")
    assert p.cloud_only == ("cloud.tex",)
    assert p.token == token


def test_unread_files_still_count_as_files(plan, root, monkeypatch):
    seen = {}
    real = move.plan_updates
    monkeypatch.setattr(move, "plan_updates", lambda sources, files, *a: (
        seen.update(sources=set(sources), files=files), real(sources, files, *a))[1])
    put(root, "binary.sty", b"\x00")
    put(root, "logo.tikz", b"%")
    plan(("plot.png", "figures/plot.png"))
    assert seen == {"sources": {"main.tex", "logo.tikz"}, "files": {"main.tex", "plot.png", "binary.sty", "logo.tikz"}}


def test_locked_file_to_replace_is_named(plan, root, share_lock, monkeypatch):
    monkeypatch.setattr("studio.files.save.RETRY_DELAYS_S", ())
    put(root, "figures/plot.png")
    share_lock[0](root / "figures/plot.png")
    with pytest.raises(FileLocked, match="plot.png"):
        plan(("plot.png", "figures/plot.png"), on_clash={"plot.png": "replace"})


def test_moved_styles(plan, root):
    put(root, "tex/thesis.CLS")
    put(root, "tex/a.sty")
    put(root, "tex/a.tikz")
    put(root, "stays.sty")
    assert plan(("tex", "figures/tex")).moved_styles == ("tex/a.sty", "tex/thesis.CLS")


# ---- Token ------------------------------------------------------------------------------------

def test_token_changes_with_content_and_choices(plan, root):
    put(root, "figures/plot.png", b"old")
    item = ("plot.png", "figures/plot.png")

    def token(choice, **kwargs):
        return plan(item, on_clash={"plot.png": choice}, **kwargs).token

    first = token("replace")
    assert first == token("replace") == token("replace", building=True)  # blocks are not part of it
    assert len({first, token("keep_both"), token("skip")}) == 3
    put(root, "figures/plot.png", b"older")
    second = token("replace")
    put(root, "main.tex", (MAIN + "% more\n").encode())
    assert len({first, second, token("replace")}) == 3


def test_planning_writes_nothing(plan, root, conn):
    put(root, "figures/plot.png", b"old")
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}, list(conn.iterdump())
    plan(("plot.png", "figures/plot.png"), on_clash={"plot.png": "replace"})
    assert ({p: p.read_bytes() for p in root.rglob("*") if p.is_file()}, list(conn.iterdump())) == before
