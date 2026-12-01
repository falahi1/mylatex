"""The public snapshot script: scan for personal details, export one clean commit, never push.

All terms below are made up. Git commands run in tmp_path repositories only.
"""
import importlib.util
import subprocess
import tarfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("make_public_snapshot", REPO / "scripts" / "make_public_snapshot.py")
snap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(snap)

ALLOWED = {"jane doe": {"LICENSE", "docs/", "server.json"}}
BANNED = ["zorblax", "jdoe@example.org", "jdoe"]


def write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def terms(findings):
    return {(f, n, t) for f, n, t in findings}


def test_clean_tree_gives_empty_list(tmp_path):
    write(tmp_path, "a.py", "print('hello')\n")
    assert snap.scan(tmp_path, ALLOWED, BANNED) == []


def test_banned_terms_are_reported_with_file_and_line_case_insensitive(tmp_path):
    write(tmp_path, "src/a.py", "ok\nsee ZORBLAX here\n")
    write(tmp_path, "b.txt", "mail JDoe@Example.org\n")
    found = terms(snap.scan(tmp_path, ALLOWED, BANNED))
    assert ("src/a.py", 2, "zorblax") in found
    assert ("b.txt", 1, "jdoe@example.org") in found
    assert ("b.txt", 1, "jdoe") in found


def test_name_is_reported_outside_allowed_files_only(tmp_path):
    write(tmp_path, "src/a.py", "# Jane Doe wrote this\n")
    write(tmp_path, "LICENSE", "Copyright Jane Doe\n")
    write(tmp_path, "docs/deep/notes.md", "Jane Doe\n")
    found = snap.scan(tmp_path, ALLOWED, BANNED)
    assert found == [("src/a.py", 1, "jane doe")]


def test_allow_list_is_exact_paths_and_prefixes_only(tmp_path):
    write(tmp_path, "server.json", "Jane Doe\n")
    write(tmp_path, "other.json", '{"url": "github.com/falahi1/mylatex", "by": "Jane Doe"}\n')
    write(tmp_path, "docs2/x.md", "Jane Doe\n")
    found = snap.scan(tmp_path, ALLOWED, BANNED)
    assert sorted(f for f, _, _ in found) == ["docs2/x.md", "other.json"]


# Built from parts so this file does not trip the scan on itself.
C = "C:"
CASES = [
    (C + "\\Users\\realname\\x", True),
    (C + "\\Users\\Realname.Surname-1\\x", True),
    (C.lower() + "/users/bob/x", True),
    (C + "\\\\Users\\\\bob\\\\x", True),  # doubled backslashes, as in an escaped string
    ("/" + "c/Users/bob/x", True),
    ("/mnt/" + "c/Users/bob/x", True),
    ("C:\\Users\\<you>\\x", False),
    ("C:\\Users\\<user>\\x", False),
    ("C:\\Users\\someone\\x", False),
    ("C:\\Users\\YOU\\x", False),
    ("C:/Users/Me/proj", False),
    ("C:/Users/a/LaTeX", False),
    ("C:\\Users\\user\\x", False),
    ("C:\\Users\\Zoë\\x", False),  # fictional placeholder name with a non-ASCII letter
    ("C:\\\\Users\\\\Zoë\\\\x", False),
    (C + "\\Users\\Jürgen\\x", True),
    (C + "\\\\Users\\\\Jürgen\\\\x", True),
    ("/c/Users/me/x", False),
    ("%USERPROFILE%\\x", False),
    ("a Users folder: `C:\\Users\\` followed by", False),
    ('assert "c:\\\\users\\\\" not in text', False),
]


@pytest.mark.parametrize("text,hit", CASES)
def test_user_profile_paths(tmp_path, text, hit):
    write(tmp_path, "a.md", text + "\n")
    found = snap.scan(tmp_path, ALLOWED, BANNED)
    assert bool(found) is hit


@pytest.mark.parametrize("sep", ["\\", "\\\\", "/"])
def test_profile_name_token_is_captured_whole_with_unicode(sep):
    text = "C:" + sep + "Users" + sep + "Jürgen" + sep + "x"
    assert snap.USER_PATH.search(text).group(1).lower() == "jürgen"


def test_file_and_folder_names_are_scanned(tmp_path):
    write(tmp_path, "zorblax-notes/a.txt", "fine\n")
    write(tmp_path, "Jane Doe.txt", "fine\n")
    write(tmp_path, "docs/Jane Doe.txt", "fine\n")
    found = terms(snap.scan(tmp_path, ALLOWED, BANNED))
    assert ("zorblax-notes/a.txt", 0, "zorblax") in found
    assert ("Jane Doe.txt", 0, "jane doe") in found
    assert not any(f.startswith("docs/") for f, _, _ in found)


def test_non_utf8_text_file_is_still_scanned(tmp_path):
    (tmp_path / "latin.txt").write_bytes(b"caf\xe9 zorblax\n")
    assert snap.scan(tmp_path, ALLOWED, BANNED) == [("latin.txt", 1, "zorblax")]


def test_lines_are_counted_by_newline_only(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"one\x0ctwo\x1cthree\nzorblax\n")
    assert snap.scan(tmp_path, ALLOWED, BANNED) == [("a.txt", 2, "zorblax")]


def test_binary_files_are_searched_as_bytes_and_utf16_and_listed(tmp_path):
    (tmp_path / "pic.png").write_bytes(b"\x89PNG\x00zorblax")
    (tmp_path / "wide.bin").write_bytes("JDoe@example.org".encode("utf-16-le") + b"\x00\x00")
    (tmp_path / "odd.bin").write_bytes(b"\x00" + "zorblax".encode("utf-16-le"))
    (tmp_path / "clean.gif").write_bytes(b"GIF\x00\x01")
    checked = []
    found = terms(snap.scan(tmp_path, ALLOWED, BANNED, checked))
    assert ("pic.png", 0, "zorblax") in found
    assert ("wide.bin", 0, "jdoe@example.org") in found
    assert ("odd.bin", 0, "zorblax") in found
    assert not any(f == "clean.gif" for f, _, _ in found)
    assert sorted(checked) == ["clean.gif", "odd.bin", "pic.png", "wide.bin"]


def test_mask_hides_email_and_local_part():
    assert snap.mask("jdoe@example.org") == "j…@…"
    assert "doe" not in snap.mask("jdoe")


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def make_source(tmp_path: Path, files: dict[str, str]) -> Path:
    src = tmp_path / "private"
    src.mkdir()
    git(src, "init", "-q")
    git(src, "config", "user.name", "Private Person")
    git(src, "config", "user.email", "jdoe@example.org")
    for rel, text in files.items():
        write(src, rel, text)
    git(src, "add", "-A")
    git(src, "commit", "-q", "-m", "private history")
    return src


def terms_file(tmp_path: Path) -> Path:
    path = tmp_path / "terms.txt"
    path.write_text("# comment\nzorblax\n\n", encoding="utf-8")
    return path


def test_main_makes_one_commit_with_noreply_identity(tmp_path):
    src = make_source(tmp_path, {"a.py": "print(1)\n", "LICENSE": "Copyright Jane Doe\n"})
    target = tmp_path / "public"
    code = snap.main(target, source=src, github_id="42", login="jdoe2", name="Jane Doe", terms_path=terms_file(tmp_path), allowed=ALLOWED)
    assert code == 0
    assert (target / "a.py").read_text() == "print(1)\n"
    assert git(target, "rev-list", "--count", "HEAD").strip() == "1"
    log = git(target, "log", "--format=%an|%ae|%cn|%ce|%s").strip()
    assert log == "Jane Doe|42+jdoe2@users.noreply.github.com|Jane Doe|42+jdoe2@users.noreply.github.com|Initial public release"
    assert "Co-Authored-By:" in git(target, "log", "-1", "--format=%B")
    assert git(target, "remote").strip() == ""
    # the private email must not be in the new repository's config or history
    assert "example.org" not in (target / ".git" / "config").read_text()


def test_main_stops_on_findings_and_makes_no_repository(tmp_path, capsys):
    src = make_source(tmp_path, {"a.py": "# zorblax\n"})
    target = tmp_path / "public"
    code = snap.main(target, source=src, github_id="42", login="jdoe2", name="Jane Doe", terms_path=terms_file(tmp_path), allowed=ALLOWED)
    assert code == 1
    assert not (target / ".git").exists()
    out = capsys.readouterr()
    assert "a.py:1" in out.out + out.err
    assert "jdoe@example.org" not in out.out + out.err


def test_main_refuses_non_empty_target_and_file_target(tmp_path):
    src = make_source(tmp_path, {"a.py": "x\n"})
    full = tmp_path / "full"
    full.mkdir()
    (full / "keep.txt").write_text("keep")
    kwargs = dict(source=src, github_id="42", login="jdoe2", name="Jane Doe", terms_path=terms_file(tmp_path), allowed=ALLOWED)
    assert snap.main(full, **kwargs) == 2
    assert (full / "keep.txt").exists()
    afile = tmp_path / "afile"
    afile.write_text("x")
    assert snap.main(afile, **kwargs) == 2


def test_main_stops_when_terms_file_is_missing(tmp_path, capsys):
    src = make_source(tmp_path, {"a.py": "x\n"})
    target = tmp_path / "public"
    code = snap.main(target, source=src, github_id="42", login="jdoe2", name="Jane Doe", terms_path=tmp_path / "missing.txt", allowed=ALLOWED)
    assert code == 2
    assert not target.exists()
    assert "incomplete" in capsys.readouterr().err


def test_main_never_pushes(tmp_path, monkeypatch):
    src = make_source(tmp_path, {"a.py": "x\n"})
    calls = []
    real = subprocess.run

    def spy(cmd, *a, **k):
        calls.append(list(cmd))
        return real(cmd, *a, **k)

    monkeypatch.setattr(snap.subprocess, "run", spy)
    code = snap.main(tmp_path / "public", source=src, github_id="42", login="jdoe2", name="Jane Doe", terms_path=terms_file(tmp_path), allowed=ALLOWED)
    assert code == 0
    assert calls
    assert not any("push" in c for c in calls)


KW = dict(github_id="42", login="jdoe2", name="Jane Doe", allowed=ALLOWED)
NOREPLY = "42+jdoe2@users.noreply.github.com"


def test_identity_environment_variables_cannot_leak_into_the_commit(tmp_path, monkeypatch):
    src = make_source(tmp_path, {"a.py": "x\n"})
    for var, value in [("GIT_AUTHOR_NAME", "Private Person"), ("GIT_AUTHOR_EMAIL", "jdoe@example.org"),
                       ("GIT_COMMITTER_NAME", "Private Person"), ("GIT_COMMITTER_EMAIL", "jdoe@example.org")]:
        monkeypatch.setenv(var, value)
    target = tmp_path / "public"
    assert snap.main(target, source=src, terms_path=terms_file(tmp_path), **KW) == 0
    assert git(target, "log", "-1", "--format=%an|%ae|%cn|%ce").strip() == f"Jane Doe|{NOREPLY}|Jane Doe|{NOREPLY}"


def test_commit_is_made_with_signing_off(tmp_path, monkeypatch):
    src = make_source(tmp_path, {"a.py": "x\n"})
    calls = []
    real = subprocess.run

    def spy(cmd, *a, **k):
        calls.append(list(cmd))
        return real(cmd, *a, **k)

    monkeypatch.setattr(snap.subprocess, "run", spy)
    assert snap.main(tmp_path / "public", source=src, terms_path=terms_file(tmp_path), **KW) == 0
    commit = [c for c in calls if "commit" in c]
    assert commit and "commit.gpgsign=false" in commit[0]


def test_check_identity_flags_wrong_identity_and_email_in_body():
    ok = f"Jane Doe\n{NOREPLY}\nJane Doe\n{NOREPLY}\nInitial public release\n"
    assert snap.check_identity(ok, "Jane Doe", NOREPLY, "jdoe@example.org") is None
    wrong = ok.replace(f"Jane Doe\n{NOREPLY}\nInitial", "Jane Doe\njdoe@example.org\nInitial")
    assert snap.check_identity(wrong, "Jane Doe", NOREPLY, "jdoe@example.org")
    leaked = ok + "see JDoe@Example.org\n"
    assert snap.check_identity(leaked, "Jane Doe", NOREPLY, "jdoe@example.org")


def test_main_stops_on_empty_terms_file_and_missing_email(tmp_path, capsys):
    src = make_source(tmp_path, {"a.py": "x\n"})
    empty = tmp_path / "empty.txt"
    empty.write_text("# only a comment\n\n", encoding="utf-8")
    assert snap.main(tmp_path / "p1", source=src, terms_path=empty, **KW) == 2
    assert not (tmp_path / "p1").exists()
    git(src, "config", "user.email", "")
    assert snap.main(tmp_path / "p2", source=src, terms_path=terms_file(tmp_path), **KW) == 2
    assert not (tmp_path / "p2").exists()
    assert "incomplete" in capsys.readouterr().err


def test_other_history_emails_are_banned_and_masked(tmp_path, capsys, monkeypatch):
    src = make_source(tmp_path, {"a.py": "x\n"})
    write(src, "b.py", "# contact old@elsewhere.net\n")
    git(src, "add", "-A")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "old@elsewhere.net")
    git(src, "commit", "-q", "-m", "second")
    monkeypatch.delenv("GIT_AUTHOR_EMAIL")
    code = snap.main(tmp_path / "public", source=src, terms_path=terms_file(tmp_path), **KW)
    out = capsys.readouterr()
    assert code == 1
    assert "b.py:1" in out.err and "o…@…" in out.err
    assert "old@elsewhere.net" not in out.out + out.err


def test_bad_github_id_is_refused(tmp_path):
    src = make_source(tmp_path, {"a.py": "x\n"})
    for bad in ["", "abc", "4 2", "１２"]:
        assert snap.main(tmp_path / "public", source=src, terms_path=terms_file(tmp_path), **{**KW, "github_id": bad}) == 2
    assert not (tmp_path / "public").exists()


def test_git_failure_removes_a_target_this_run_created(tmp_path, capsys):
    src = make_source(tmp_path, {"a.py": "x\n"})
    target = tmp_path / "public"
    assert snap.main(target, source=src, ref="no-such-ref", terms_path=terms_file(tmp_path), **KW) == 2
    assert not target.exists()
    assert "no-such-ref" in capsys.readouterr().err


def test_git_failure_leaves_a_target_that_already_existed(tmp_path, capsys):
    src = make_source(tmp_path, {"a.py": "x\n"})
    target = tmp_path / "public"
    target.mkdir()
    assert snap.main(target, source=src, ref="no-such-ref", terms_path=terms_file(tmp_path), **KW) == 2
    assert target.is_dir()
    assert "left" in capsys.readouterr().err


def test_identity_mismatch_removes_the_committed_target_despite_read_only_objects(tmp_path, monkeypatch, capsys):
    src = make_source(tmp_path, {"a.py": "x\n"})
    monkeypatch.setattr(snap, "check_identity", lambda *a: "forced mismatch")
    target = tmp_path / "public"
    assert snap.main(target, source=src, terms_path=terms_file(tmp_path), **KW) == 2
    assert not target.exists()
    assert "Removed" in capsys.readouterr().err


def test_commit_runs_without_hooks(tmp_path, monkeypatch):
    src = make_source(tmp_path, {"a.py": "x\n"})
    calls = []
    real = subprocess.run

    def spy(cmd, *a, **k):
        calls.append(list(cmd))
        return real(cmd, *a, **k)

    monkeypatch.setattr(snap.subprocess, "run", spy)
    assert snap.main(tmp_path / "public", source=src, terms_path=terms_file(tmp_path), **KW) == 0
    commit = [c for c in calls if "commit" in c][0]
    assert "--no-verify" in commit and "core.hooksPath=" in commit


def test_git_failure_message_names_the_subcommand(tmp_path, capsys):
    src = make_source(tmp_path, {"a.py": "x\n"})
    snap.main(tmp_path / "public", source=src, ref="no-such-ref", terms_path=terms_file(tmp_path), **KW)
    assert "git archive failed" in capsys.readouterr().err


def test_non_git_export_errors_clean_up_too(tmp_path, monkeypatch, capsys):
    src = make_source(tmp_path, {"a.py": "x\n"})

    def boom(*a):
        raise tarfile.ReadError("bad archive")

    monkeypatch.setattr(snap, "export_tree", boom)
    target = tmp_path / "public"
    assert snap.main(target, source=src, terms_path=terms_file(tmp_path), **KW) == 2
    assert not target.exists()
    assert "ReadError" in capsys.readouterr().err
