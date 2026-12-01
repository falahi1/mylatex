"""Make the public repository's single commit from a clean export of the tracked tree.

The private history holds personal details, so the public repository starts from a
snapshot: `git archive` of one ref, scanned for those details, then one new commit
under the credit name and a GitHub no-reply address. Nothing here pushes.

Usage (PowerShell): python scripts/make_public_snapshot.py <empty-or-new-target> --github-id 184017376
"""
import argparse
import io
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TERMS_FILE = Path(__file__).resolve().parent / "snapshot-private-terms.txt"

NAME = "Fazley Alahi"
LOGIN = "falahi1"
TRAILER = "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"

# Where the credit name and login may appear: exact paths, or a prefix ending in "/".
ALLOWED_PATHS = {
    "LICENSE",
    "README.md",
    "pyproject.toml",
    ".claude-plugin/plugin.json",
    ".claude-plugin/marketplace.json",
    "server.json",
    "gemini-extension.json",
    "scripts/make_public_snapshot.py",  # holds the constants
    ".github/",
    "docs/",
    "tests/",
}
ALLOWED = {NAME.lower(): ALLOWED_PATHS, LOGIN: ALLOWED_PATHS}

# Author and committer emails that may stay in the source history without being banned.
HARMLESS_EMAILS = {"noreply@anthropic.com"}

# A Windows profile path is a finding unless the folder name is a placeholder. Forms: drive C with a
# backslash or slash, doubled backslashes as in escaped strings, and Git Bash or WSL mounts of drive C.
# A real name token (word characters, dot, hyphen; Unicode letters count) must follow, so prose such as "the Users folder, then" or a bare "C:\Users\" is not one.
# <you> and %USERPROFILE% start with a character outside the token class, so they never match.
USER_PATH = re.compile(r"(?:c:[\\/]+|(?<![A-Za-z0-9])/(?:mnt/)?c/)users[\\/]+([\w.-]+)", re.IGNORECASE)
# "zoë" is a fictional name used by the non-ASCII path tests.
PLACEHOLDER_USERS = {"you", "user", "someone", "me", "a", "zoë"}
USER_PATH_TERM = "c:\\users\\<name>"


def mask(term: str) -> str:
    """First character only, so findings can be printed without leaking the term."""
    if "@" in term:
        return term[0] + "…@…"
    return term[0] + "…"


def path_allowed(rel: str, patterns: set[str]) -> bool:
    return any(rel.startswith(p) if p.endswith("/") else rel == p for p in patterns)


def user_path_hit(text: str) -> bool:
    return any(m.group(1).lower() not in PLACEHOLDER_USERS for m in USER_PATH.finditer(text))


def text_hits(low: str, rel: str, allowed: dict[str, set[str]], banned_low: list[str]) -> list[str]:
    """Terms found in one lowercased string (a line, a path or a decoded binary)."""
    hits = [t for t in banned_low if t in low]
    hits += [t.lower() for t, pats in allowed.items() if t.lower() in low and not path_allowed(rel, pats)]
    if user_path_hit(low):
        hits.append(USER_PATH_TERM)
    return hits


def scan(
    root: Path,
    allowed: dict[str, set[str]],
    banned: list[str] | tuple[str, ...] = (),
    binaries_checked: list[str] | None = None,
) -> list[tuple[str, int, str]]:
    """Return (file, line, term) for every personal detail under root.

    `banned` terms are always findings. `allowed` maps a term to the paths where it is fine.
    Matching is case-insensitive. File and folder names are checked too (reported at line 0).
    Binary files (a NUL byte) are searched as raw bytes, as UTF-8, Latin-1 and UTF-16-LE at both
    byte alignments, and reported at line 0; their paths are appended to `binaries_checked`.
    """
    banned_low = [t.lower() for t in banned]
    findings: list[tuple[str, int, str]] = []
    for path in sorted(p for p in root.rglob("*") if p.is_file() and p.relative_to(root).parts[0] != ".git"):
        rel = path.relative_to(root).as_posix()
        for term in dict.fromkeys(text_hits(rel.lower(), rel, allowed, banned_low)):
            findings.append((rel, 0, term))
        data = path.read_bytes()
        if b"\x00" in data:
            if binaries_checked is not None:
                binaries_checked.append(rel)
            variants = [
                data.decode("utf-8", errors="replace").lower(),
                data.decode("latin-1").lower(),
                data.decode("utf-16-le", errors="ignore").lower(),
                data[1:].decode("utf-16-le", errors="ignore").lower(),
            ]
            seen: dict[str, None] = {}
            for v in variants:
                seen.update(dict.fromkeys(text_hits(v, rel, allowed, banned_low)))
            findings += [(rel, 0, term) for term in seen]
            continue
        text = data.decode("utf-8", errors="replace")
        for number, line in enumerate(text.split("\n"), start=1):
            for term in dict.fromkeys(text_hits(line.lower(), rel, allowed, banned_low)):
                findings.append((rel, number, term))
    return findings


def run_git(*args: str, cwd: Path | None = None, binary: bool = False, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=not binary, env=env)


def load_terms(terms_path: Path) -> list[str] | None:
    if not terms_path.is_file():
        return None
    lines = (line.strip() for line in terms_path.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def export_tree(source: Path, ref: str, target: Path) -> None:
    """Extract `git archive` of ref into target, using Python's tarfile so no external tar is needed."""
    data = run_git("-C", str(source), "archive", "--format=tar", ref, binary=True).stdout
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as tar:
        tar.extractall(target, filter="data")


def check_identity(log_output: str, name: str, noreply: str, email: str) -> str | None:
    """Return a problem description if the new commit's identity or body is wrong, else None."""
    lines = log_output.split("\n")
    if lines[:4] != [name, noreply, name, noreply]:
        return "the commit's author or committer is not the credit identity"
    if email.lower() in log_output.lower():
        return "the commit message contains the private email"
    return None


def git_subcommand(cmd: list) -> str:
    """The git subcommand in an argument list, skipping the -C and -c options and their values."""
    args = iter(str(a) for a in cmd[1:])
    for arg in args:
        if arg in ("-C", "-c"):
            next(args, None)
        elif not arg.startswith("-"):
            return arg
    return "?"


def failure_message(error: Exception) -> str:
    if isinstance(error, subprocess.CalledProcessError):
        err = error.stderr
        if isinstance(err, bytes):
            err = err.decode("utf-8", errors="replace")
        return f"git {git_subcommand(error.cmd)} failed: {(err or '').strip()}"
    return f"The export failed: {type(error).__name__}: {error}"


def main(
    target: Path,
    source: Path = ROOT,
    ref: str = "HEAD",
    github_id: str = "",
    login: str = LOGIN,
    name: str = NAME,
    terms_path: Path = TERMS_FILE,
    allowed: dict[str, set[str]] = ALLOWED,
) -> int:
    target = Path(target)
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        print(f"The target {target} exists and is not an empty folder. Choose a new path.", file=sys.stderr)
        return 2
    if not re.fullmatch(r"[0-9]+", github_id):
        print("--github-id must be the numeric GitHub user id.", file=sys.stderr)
        return 2
    terms = load_terms(terms_path)
    if terms is None:
        print(f"{terms_path} is missing, so the scan would be incomplete. Create it (one term per line) and run again.", file=sys.stderr)
        return 2
    if not terms:
        print(f"{terms_path} has no terms, so the scan would be incomplete. Add one term per line and run again.", file=sys.stderr)
        return 2

    # The private email is read at run time and only ever printed masked.
    email = subprocess.run(["git", "-C", str(source), "config", "user.email"], capture_output=True, text=True).stdout.strip()
    if not email:
        print("The source repository has no user.email, so the email scan would be incomplete. Set it and run again.", file=sys.stderr)
        return 2
    noreply = f"{github_id}+{login}@users.noreply.github.com"
    try:
        history = run_git("-C", str(source), "log", "--all", "--format=%ae%n%ce").stdout.split()
    except subprocess.CalledProcessError as error:
        print(failure_message(error), file=sys.stderr)
        return 2

    labels = {t.lower(): f"private term {i}" for i, t in enumerate(terms, start=1)}
    banned = list(terms)
    local_part = email.split("@")[0]
    for extra in dict.fromkeys(h for h in history if h.lower() not in HARMLESS_EMAILS | {noreply.lower()}):
        banned.append(extra)
        labels[extra.lower()] = f"author or committer email {mask(extra)}"
    banned += [email, local_part]
    labels[email.lower()] = f"email {mask(email)}"
    labels[local_part.lower()] = f"email local part {mask(local_part)}"

    created = not target.exists()
    target.mkdir(parents=True, exist_ok=True)
    try:
        export_tree(source, ref, target)
        binaries: list[str] = []
        findings = scan(target, allowed, banned, binaries)
        print(f"Binary files checked as raw bytes and UTF-16 ({len(binaries)}): {', '.join(binaries) or 'none'}")
        if findings:
            print(f"{len(findings)} personal detail(s) found. The target {target} holds the export but no repository.", file=sys.stderr)
            for rel, number, term in findings:
                print(f"  {rel}:{number}  {labels.get(term, term)}", file=sys.stderr)
            return 1

        # Git reads identity from these variables before repository config, so set them explicitly.
        env = {
            **os.environ,
            "GIT_AUTHOR_NAME": name,
            "GIT_AUTHOR_EMAIL": noreply,
            "GIT_COMMITTER_NAME": name,
            "GIT_COMMITTER_EMAIL": noreply,
        }
        run_git("init", "-q", "-b", "main", cwd=target, env=env)
        run_git("config", "user.name", name, cwd=target, env=env)
        run_git("config", "user.email", noreply, cwd=target, env=env)
        run_git("add", "-A", cwd=target, env=env)
        # Signing is off because a signing key's user id could hold the private email.
        # No hooks either: user or global hooks must not be able to touch the commit.
        run_git("-c", "commit.gpgsign=false", "-c", "core.hooksPath=", "commit", "--no-verify", "-q", "-m", "Initial public release", "-m", TRAILER, cwd=target, env=env)
        shown = run_git("log", "-1", "--format=%an%n%ae%n%cn%n%ce%n%B", cwd=target, env=env).stdout
    except (subprocess.CalledProcessError, tarfile.TarError, OSError) as error:
        print(failure_message(error), file=sys.stderr)
        return fail_cleanup(target, created)
    problem = check_identity(shown, name, noreply, email)
    if problem:
        print(f"Stopping: {problem}.", file=sys.stderr)
        return fail_cleanup(target, created)
    print(f"Scan clean. One local commit in {target} as {name} <{noreply}>. Nothing was pushed.")
    return 0


def fail_cleanup(target: Path, created: bool) -> int:
    if created:
        # Git's object files are read-only, which makes rmtree fail on Windows: clear the bit and retry.
        def clear_read_only(function, path, _error):
            os.chmod(path, stat.S_IWRITE)
            function(path)

        try:
            shutil.rmtree(target, onexc=clear_read_only)
        except OSError:
            pass  # reported below by the exists() check
        if target.exists():
            print(f"Could not remove {target}. Delete it by hand: it may hold a wrong commit.", file=sys.stderr)
        else:
            print(f"Removed {target}, which this run created.", file=sys.stderr)
    else:
        print(f"{target} existed before this run, so it was left as it is.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("target", type=Path, help="new or empty folder for the public repository")
    parser.add_argument("--github-id", required=True, help="numeric GitHub user id for the no-reply address")
    parser.add_argument("--source", type=Path, default=ROOT, help="private repository (default: this one)")
    parser.add_argument("--ref", default="HEAD", help="ref to export (default: HEAD)")
    args = parser.parse_args()
    sys.exit(main(args.target, source=args.source, ref=args.ref, github_id=args.github_id))
