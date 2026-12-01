import re
from pathlib import Path


def test_every_direct_dependency_has_a_licence_row():
    deps = re.findall(r'"([A-Za-z0-9_-]+)==', Path("pyproject.toml").read_text())
    record = Path("docs/LICENCES.md").read_text(encoding="utf-8").lower()
    assert deps and [d for d in deps if f"| {d.lower()} " not in record] == []
