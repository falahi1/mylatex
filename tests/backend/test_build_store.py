import pytest

from studio.build.store import (
    create_build, get_build, get_problems, list_builds, mark_interrupted, prune_builds, save_problems,
    set_status, synctex_path_for,
)
from studio.diagnostics.problems import Problem

from conftest import insert_project


def test_mark_interrupted_on_restart(conn, paths):
    insert_project(conn, "p")
    create_build(conn, "b", "p", "main.tex", "pdflatex")
    set_status(conn, "b", "running")
    assert mark_interrupted(conn) == 1
    r = get_build(conn, "b")
    assert (r.status, r.failure_code) == ("failed", "interrupted") and r.finished_at


def test_mark_interrupted_leaves_finished_builds(conn, paths):
    insert_project(conn, "p")
    create_build(conn, "ok", "p", "main.tex", "pdflatex")
    set_status(conn, "ok", "succeeded")
    create_build(conn, "q", "p", "main.tex", "pdflatex")
    assert mark_interrupted(conn) == 1
    assert get_build(conn, "ok").status == "succeeded" and get_build(conn, "q").status == "failed"


def test_prune_keeps_recent_builds_and_previews(conn, paths):
    insert_project(conn, "p")
    d = paths.previews / "p"; d.mkdir(parents=True)
    for i in range(7):
        create_build(conn, f"b{i}", "p", "main.tex", "pdflatex")
        (d / f"b{i}.pdf").write_bytes(b"%PDF")
        set_status(conn, f"b{i}", "succeeded", pdf_preview_path=str(d / f"b{i}.pdf"))
    prune_builds(conn, paths, "p", keep=6, keep_previews=5)
    assert sorted(b.id for b in list_builds(conn, "p")) == [f"b{i}" for i in range(1, 7)]
    assert sorted(f.stem for f in d.iterdir()) == [f"b{i}" for i in range(2, 7)]
    assert get_build(conn, "b1").pdf_preview_path is None


def test_prune_keeps_latest_and_last_good_preview(conn, paths):
    insert_project(conn, "p")
    d = paths.previews / "p"; d.mkdir(parents=True)
    for i in range(3):
        create_build(conn, f"b{i}", "p", "main.tex", "pdflatex")
        (d / f"b{i}.pdf").write_bytes(b"%PDF")
        set_status(conn, f"b{i}", "succeeded", pdf_preview_path=str(d / f"b{i}.pdf"))
    create_build(conn, "bad", "p", "main.tex", "pdflatex")  # the latest build failed: it has no preview
    set_status(conn, "bad", "failed")
    prune_builds(conn, paths, "p")
    assert [f.stem for f in d.iterdir()] == ["b2"]  # the last good one
    assert get_build(conn, "b1").pdf_preview_path is None and get_build(conn, "b2").pdf_preview_path
    create_build(conn, "b3", "p", "main.tex", "pdflatex")  # the latest build is good: only its preview stays
    (d / "b3.pdf").write_bytes(b"%PDF")
    set_status(conn, "b3", "succeeded", pdf_preview_path=str(d / "b3.pdf"))
    prune_builds(conn, paths, "p")
    assert [f.stem for f in d.iterdir()] == ["b3"]


def test_pruning_a_preview_deletes_its_synctex_copy(conn, paths):
    insert_project(conn, "p")
    d = paths.previews / "p"; d.mkdir(parents=True)
    for i in range(2):
        create_build(conn, f"b{i}", "p", "main.tex", "pdflatex")
        (d / f"b{i}.pdf").write_bytes(b"%PDF")
        synctex_path_for(d / f"b{i}.pdf").write_bytes(b"sync")
        set_status(conn, f"b{i}", "succeeded", pdf_preview_path=str(d / f"b{i}.pdf"))
    prune_builds(conn, paths, "p", keep_previews=1)
    assert synctex_path_for(d / "b0.pdf").name == "b0.synctex.gz"
    assert not synctex_path_for(d / "b0.pdf").exists() and synctex_path_for(d / "b1.pdf").exists()


def test_prune_never_deletes_outside_the_previews_folder(conn, paths, tmp_path):
    insert_project(conn, "p")
    outside = tmp_path / "keep.pdf"; outside.write_bytes(b"%PDF")
    create_build(conn, "old", "p", "main.tex", "pdflatex")
    set_status(conn, "old", "succeeded", pdf_preview_path=str(outside))
    create_build(conn, "new", "p", "main.tex", "pdflatex")
    prune_builds(conn, paths, "p", keep=1)
    assert get_build(conn, "old") is None and outside.exists()


def test_problems_round_trip_and_are_capped(conn):
    insert_project(conn, "p")
    create_build(conn, "b", "p", "main.tex", "pdflatex")
    probs = [Problem("error", "latex_error", "main.tex", i, f"m{i}", "x") for i in range(2500)]
    save_problems(conn, "b", probs)
    got = get_problems(conn, "b")
    assert len(got) == 2000 and got[0] == probs[0] and got[-1].line == 1999
    save_problems(conn, "b", probs[:3])
    assert len(get_problems(conn, "b")) == 3


def test_problem_detail_round_trips(conn):
    insert_project(conn, "p")
    create_build(conn, "b", "p", "main.tex", "pdflatex")
    probs = [Problem("error", "missing_package", "main.tex", 3, "m", "x", {"file": "natbib.sty"}),
             Problem("warning", "latex_warning", None, None, "w")]
    save_problems(conn, "b", probs)
    assert get_problems(conn, "b") == probs  # detail {"file": ...} and None both survive


def test_cap_keeps_errors_first_then_warnings_in_log_order(conn):
    insert_project(conn, "p")
    create_build(conn, "b", "p", "main.tex", "pdflatex")
    probs = [Problem("warning", "overfull", "main.tex", i, f"w{i}") for i in range(2599)]
    probs.append(Problem("error", "latex_error", "main.tex", 9, "the error"))
    probs.insert(5, Problem("info", "note", None, None, "n"))
    probs.insert(10, Problem("error", "latex_error", "main.tex", 1, "first error"))
    save_problems(conn, "b", probs)
    got = get_problems(conn, "b")
    assert len(got) == 2000
    assert [p.message for p in got[:2]] == ["first error", "the error"]
    assert [p.message for p in got[2:5]] == ["w0", "w1", "w2"]  # warnings keep log order
    assert not any(p.severity == "info" for p in got)  # info goes last, so the cap drops it first


def test_list_builds_limit_and_project_scope(conn):
    insert_project(conn, "p")
    insert_project(conn, "q")
    for i in range(5):
        create_build(conn, f"p{i}", "p", "main.tex", "pdflatex")
    create_build(conn, "q0", "q", "main.tex", "pdflatex")
    assert [b.id for b in list_builds(conn, "p", limit=2)] == ["p4", "p3"]
    assert {b.project_id for b in list_builds(conn, "p")} == {"p"} and len(list_builds(conn, "p")) == 5


def test_prune_only_touches_its_own_project(conn, paths):
    insert_project(conn, "p")
    insert_project(conn, "q")
    for i in range(3):
        create_build(conn, f"q{i}", "q", "main.tex", "pdflatex")
    for i in range(3):
        create_build(conn, f"p{i}", "p", "main.tex", "pdflatex")
    prune_builds(conn, paths, "p", keep=1)
    assert len(list_builds(conn, "p")) == 1 and len(list_builds(conn, "q")) == 3


def test_prune_survives_a_preview_locked_by_a_viewer(conn, paths, share_lock):
    lock, release = share_lock
    insert_project(conn, "p")
    d = paths.previews / "p"; d.mkdir(parents=True)
    for i in range(2):
        create_build(conn, f"b{i}", "p", "main.tex", "pdflatex")
        (d / f"b{i}.pdf").write_bytes(b"%PDF")
        set_status(conn, f"b{i}", "succeeded", pdf_preview_path=str(d / f"b{i}.pdf"))
    lock(d / "b0.pdf")
    prune_builds(conn, paths, "p", keep=1)  # b0 is pruned but its file is locked: no exception
    release()
    assert [b.id for b in list_builds(conn, "p")] == ["b1"]


@pytest.mark.parametrize("status", ["queued", "preparing", "running", "parsing"])
def test_mark_interrupted_covers_every_active_status(conn, status):
    insert_project(conn, "p")
    create_build(conn, "b", "p", "main.tex", "pdflatex")
    set_status(conn, "b", status)
    assert mark_interrupted(conn) == 1 and get_build(conn, "b").failure_code == "interrupted"


def test_set_status_stamps_times_and_rejects_unknown_fields(conn):
    insert_project(conn, "p")
    create_build(conn, "b", "p", "main.tex", "pdflatex")
    set_status(conn, "b", "running")
    assert get_build(conn, "b").started_at
    set_status(conn, "b", "failed", failure_code="x", exit_code=3, error_count=2)
    r = get_build(conn, "b")
    assert (r.finished_at is not None, r.failure_code, r.exit_code, r.error_count) == (True, "x", 3, 2)
    with pytest.raises(ValueError):
        set_status(conn, "b", "failed", project_id="x")


@pytest.mark.parametrize("raw", ["{not json", "", "[1,2]", "3", '"text"'])
def test_unreadable_or_non_object_detail_reads_as_none(conn, raw):
    insert_project(conn, "p")
    create_build(conn, "b", "p", "main.tex", "pdflatex")
    save_problems(conn, "b", [Problem("warning", "latex_warning", None, None, "w", "x", {"a": 1})])
    conn.execute("UPDATE problems SET detail_json = ? WHERE build_id = 'b'", (raw,))
    ps = get_problems(conn, "b")
    assert len(ps) == 1 and ps[0].detail is None and ps[0].message == "w"


def test_prune_also_keeps_each_profiles_newest_successful_build(conn, paths):
    from studio.build.profile import Snapshot
    from studio.projects.profiles import add_main_file, create_profile

    insert_project(conn, "p")
    main = add_main_file(conn, "p", "main.tex")
    a, b = main.profiles[0], create_profile(conn, main.id, name="B")

    def build(id, profile, status):
        snap = Snapshot(profile.id, profile.name, "pdflatex", "auto", (), "main", 120, 4096)
        create_build(conn, id, "p", "main.tex", "pdflatex", root_id=main.id, profile_id=profile.id, snapshot=snap)
        set_status(conn, id, status)

    build("b-old-ok", b, "succeeded")
    build("b-old-bad", b, "failed")
    build("a-old-ok", a, "succeeded")
    for i in range(3):
        build(f"a{i}", a, "succeeded")
    conn.execute("INSERT INTO build_inputs (build_id, rel_path) VALUES ('b-old-ok', 'ch.tex')")
    prune_builds(conn, paths, "p", keep=3)
    assert sorted(x.id for x in list_builds(conn, "p")) == ["a0", "a1", "a2", "b-old-ok"]
    assert conn.execute("SELECT rel_path FROM build_inputs WHERE build_id = 'b-old-ok'").fetchall()[0][0] == "ch.tex"


def test_create_build_stores_the_snapshot(conn, paths):
    from studio.build.profile import Snapshot

    insert_project(conn, "p")
    create_build(conn, "old", "p", "sub/main.tex", "pdflatex")  # no profile: the main file's name is the job
    assert (get_build(conn, "old").job_name, get_build(conn, "old").profile_snapshot) == ("main", None)
    snap = Snapshot(None, "Default", "xelatex", "none", ("-8bit",), "handout", 60, 2048)
    create_build(conn, "new", "p", "main.tex", "xelatex", snapshot=snap)
    row = get_build(conn, "new")
    assert row.job_name == "handout" and Snapshot.from_json(row.profile_snapshot) == snap
