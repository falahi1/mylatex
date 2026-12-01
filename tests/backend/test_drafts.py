import json

from studio.files.drafts import (Draft, adopt_orphan_drafts, all_drafts, clear_all_drafts, clear_draft,
                                 list_drafts, record_project, write_draft)
from studio.projects.registry import open_project

from conftest import insert_project

NOW = "2026-11-07T00:00:00+00:00"


def test_draft_round_trip_and_clear(paths):
    d = Draft("ch/é.tex", "text", "abc", "utf-8", "lf", "2026-11-01T00:00:00+00:00")
    write_draft(paths, "p1", d)
    assert list_drafts(paths, "p1") == [d]
    clear_draft(paths, "p1", "ch/é.tex")
    assert list_drafts(paths, "p1") == []


def test_corrupt_draft_is_skipped_not_fatal(paths):
    write_draft(paths, "p1", Draft("a.tex", "t", None, "utf-8", "lf", "2026-11-01T00:00:00+00:00"))
    next((paths.drafts / "p1").iterdir()).write_text("{not json")
    assert list_drafts(paths, "p1") == []


def test_clear_all_and_missing_are_noops(paths):
    assert list_drafts(paths, "nope") == []
    clear_draft(paths, "nope", "a.tex")
    write_draft(paths, "p1", Draft("a.tex", "t", None, "utf-8", "lf", "2026-11-01T00:00:00+00:00"))
    write_draft(paths, "p1", Draft("b.tex", "t", None, "utf-8", "lf", "2026-11-01T00:00:00+00:00"))
    clear_all_drafts(paths, "p1")
    assert list_drafts(paths, "p1") == []


def test_list_drafts_skips_malformed_entries_with_a_log_line(paths, caplog):
    import json
    good = Draft("a.tex", "t", None, "utf-8", "lf", "2026-11-01T00:00:00+00:00")
    write_draft(paths, "p1", good)
    d = paths.drafts / "p1"
    (d / "bad.json").write_text(json.dumps({**good.__dict__, "encoding": "ebcdic"}), encoding="utf-8")
    with caplog.at_level("WARNING"):
        assert list_drafts(paths, "p1") == [good]
    assert "bad.json" in caplog.text and (d / "bad.json").exists()


def test_list_drafts_skips_lone_surrogates_and_deep_json(paths):
    import json
    good = Draft("a.tex", "t", None, "utf-8", "lf", "2026-11-01T00:00:00+00:00")
    write_draft(paths, "p1", good)
    d = paths.drafts / "p1"
    (d / "surrogate.json").write_text(json.dumps({**good.__dict__, "content": "\ud800"}), encoding="utf-8")
    (d / "deep.json").write_text("[" * 200_000, encoding="utf-8")
    assert list_drafts(paths, "p1") == [good]
    assert (d / "surrogate.json").exists() and (d / "deep.json").exists()


def test_case_variants_of_a_path_share_one_draft(paths):
    write_draft(paths, "p1", Draft("Case.tex", "old", None, "utf-8", "lf", "2026-11-01T00:00:00+00:00"))
    write_draft(paths, "p1", Draft("case.tex", "new", None, "utf-8", "lf", "2026-11-01T00:00:01+00:00"))
    assert [d.content for d in list_drafts(paths, "p1")] == ["new"]
    clear_draft(paths, "p1", "CASE.TEX")
    assert list_drafts(paths, "p1") == []


def test_project_info_not_listed_as_draft(paths):
    record_project(paths, "p1", "C:/x", "x")
    record_project(paths, "p1", "C:/x", "x")  # unchanged content: no rewrite needed, still fine
    assert (paths.drafts / "p1" / "project.info").is_file()
    assert list_drafts(paths, "p1") == []


def _orphan(paths, folder, content="unsaved"):
    record_project(paths, "dead", str(folder.resolve()), "proj")
    write_draft(paths, "dead", Draft("main.tex", content, None, "utf-8", "lf", NOW))


def test_orphan_drafts_adopted_on_reopen(conn, paths, tmp_path):
    folder = tmp_path / "proj"; folder.mkdir(); (folder / "main.tex").write_text("x")
    _orphan(paths, folder)
    p = open_project(conn, paths, folder)
    assert [d.content for d in list_drafts(paths, p.id)] == ["unsaved"]
    assert not (paths.drafts / "dead").exists()
    assert json.loads((paths.drafts / p.id / "project.info").read_text())["project_id"] == p.id


def test_orphan_for_other_folder_or_known_project_is_left(conn, paths, tmp_path):
    a = tmp_path / "a"; a.mkdir(); b = tmp_path / "b"; b.mkdir()
    _orphan(paths, a)
    p = open_project(conn, paths, b, confirm_no_tex=True)
    assert list_drafts(paths, p.id) == [] and (paths.drafts / "dead").exists()
    # a known project's folder is never adopted from
    insert_project(conn, "dead")
    q = open_project(conn, paths, a, confirm_no_tex=True)
    assert list_drafts(paths, q.id) == []


def test_existing_draft_wins_and_orphan_copy_is_kept(conn, paths, tmp_path):
    folder = tmp_path / "proj"; folder.mkdir()
    p = open_project(conn, paths, folder, confirm_no_tex=True)
    write_draft(paths, p.id, Draft("main.tex", "new", None, "utf-8", "lf", NOW))
    _orphan(paths, folder, "old")
    assert adopt_orphan_drafts(conn, paths, p.id, folder.resolve()) == 0
    assert [d.content for d in list_drafts(paths, p.id)] == ["new"]
    assert len(list((paths.drafts / p.id).glob("*.orphan"))) == 1


def test_all_drafts_lists_orphans_as_unknown(conn, paths, tmp_path):
    folder = tmp_path / "proj"; folder.mkdir()
    _orphan(paths, folder)
    other = tmp_path / "other"; other.mkdir()
    p = open_project(conn, paths, other, confirm_no_tex=True)  # unrelated known project
    write_draft(paths, p.id, Draft("a.tex", "t", None, "utf-8", "lf", NOW))
    got = {d.project_id: d for d in all_drafts(conn, paths)}
    assert got["dead"].known is False and got["dead"].project_name == "proj"
    assert got["dead"].project_path == str(folder.resolve()) and got["dead"].path == "main.tex"
    assert got[p.id].known is True and got[p.id].project_name == p.name


def test_repeated_collisions_never_overwrite_orphan_copies(conn, paths, tmp_path):
    folder = tmp_path / "proj"; folder.mkdir()
    p = open_project(conn, paths, folder, confirm_no_tex=True)
    write_draft(paths, p.id, Draft("main.tex", "own", None, "utf-8", "lf", NOW))
    for name, text in (("dead1", "first"), ("dead2", "second")):
        record_project(paths, name, str(folder.resolve()), "proj")
        write_draft(paths, name, Draft("main.tex", text, None, "utf-8", "lf", NOW))
    assert adopt_orphan_drafts(conn, paths, p.id, folder.resolve()) == 0
    d = paths.drafts / p.id
    texts = sorted(json.loads(f.read_text(encoding="utf-8"))["content"]
                   for f in d.iterdir() if f.name != "project.info")
    assert texts == ["first", "own", "second"]
    assert [x.content for x in list_drafts(paths, p.id)] == ["own"]


def test_damaged_project_info_does_not_block_open(conn, paths, tmp_path):
    for name, bad in (("bad1", {"path": "C:/x\x00y"}), ("bad2", {"path": 5}), ("bad3", {"path": "\x00"})):
        (paths.drafts / name).mkdir(parents=True)
        (paths.drafts / name / "project.info").write_text(json.dumps(bad), encoding="utf-8")
    folder = tmp_path / "proj"; folder.mkdir()
    p = open_project(conn, paths, folder, confirm_no_tex=True)
    assert list_drafts(paths, p.id) == []


def test_failed_file_move_is_logged_and_left_in_place(conn, paths, tmp_path, monkeypatch):
    folder = tmp_path / "proj"; folder.mkdir()
    _orphan(paths, folder)
    def boom(src, dst):
        raise PermissionError("locked")
    monkeypatch.setattr("studio.files.drafts.os.replace", boom)
    p = open_project(conn, paths, folder, confirm_no_tex=True)
    assert list_drafts(paths, p.id) == [] and len(list_drafts(paths, "dead")) == 1
    assert (paths.drafts / "dead" / "project.info").exists()


def test_project_info_round_trips_a_lone_surrogate_path(paths):
    record_project(paths, "p1", "C:/x\ud800y", "n")
    info = json.loads((paths.drafts / "p1" / "project.info").read_text(encoding="ascii"))
    assert info["path"] == "C:/x\ud800y"


def test_all_drafts_without_project_info_falls_back_to_id(conn, paths):
    write_draft(paths, "lost", Draft("a.tex", "t", None, "utf-8", "lf", NOW))
    [d] = all_drafts(conn, paths)
    assert (d.project_id, d.project_name, d.project_path, d.known) == ("lost", "lost", "", False)
