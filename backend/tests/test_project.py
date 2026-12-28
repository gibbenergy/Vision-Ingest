"""Project-level checks that keep test setup and repo invariants in sync."""
from pathlib import Path
import json
import re

REPO_ROOT = Path(__file__).resolve().parents[2]


def _parse_pinned_requirements(path: Path) -> dict[str, str]:
    pins: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or "==" not in line:
            continue
        match = re.match(r"^([A-Za-z0-9_.-]+)(?:\[[^\]]+\])?==(.+)$", line)
        if match:
            pins[match.group(1).lower()] = match.group(2).strip()
    return pins


def test_test_requirements_match_app_versions():
    app_pins = _parse_pinned_requirements(REPO_ROOT / "requirements.txt")
    test_pins = _parse_pinned_requirements(REPO_ROOT / "backend" / "tests" / "requirements.txt")

    shared = set(app_pins) & set(test_pins)
    assert shared, "Expected shared packages between requirements.txt and backend/tests/requirements.txt"

    mismatches = {
        pkg: (app_pins[pkg], test_pins[pkg])
        for pkg in sorted(shared)
        if app_pins[pkg] != test_pins[pkg]
    }
    assert not mismatches, f"Version mismatch between app and test requirements: {mismatches}"


def test_every_package_has_one_fixed_version():
    """start.bat only installs requirements.lock, so a package that is missing there is never installed."""
    def names(pins):
        return {name.replace("_", "-"): version for name, version in pins.items()}

    app = names(_parse_pinned_requirements(REPO_ROOT / "requirements.txt"))
    lock = names(_parse_pinned_requirements(REPO_ROOT / "requirements.lock"))
    lines = [line for line in (REPO_ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines() if re.match(r"\w", line)]
    assert len(app) == len(lines), "a package in requirements.txt has no fixed version"
    assert {name: lock.get(name) for name in app} == app
    assert "requirements.lock" in (REPO_ROOT / "start.bat").read_text(encoding="utf-8")


def test_the_same_name_and_version_everywhere(client):
    package = json.loads((REPO_ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((REPO_ROOT / "frontend" / "package-lock.json").read_text(encoding="utf-8"))
    changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    server = client[0].get("/").json()
    assert (server["message"], server["version"]) == ("VisionIngest", package["version"])
    assert (lock["name"], lock["version"]) == (package["name"], package["version"]) == ("visioningest", package["version"])
    assert re.search(r"^## \[(.+?)\]", changelog, flags=re.M)[1] == package["version"]


def test_the_readme_lists_the_types_in_the_menu(client):
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    menu = client[0].get("/api/templates").json()
    assert f"These {menu['count']} types" in readme
    listed = dict(re.findall(r"^- \*\*(.+?)\*\*: (.+)$", readme, flags=re.M))
    for category, types in menu["categories"].items():
        assert sorted(listed[category].split(", ")) == sorted(item["name"] for item in types)
