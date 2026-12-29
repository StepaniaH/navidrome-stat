"""Guard local sensitive data, build context hygiene, and dependency lock sync."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _patterns(path: Path) -> set[str]:
    return {
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }


def _pinned_packages(path: Path) -> dict[str, str]:
    pins: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "==" in stripped:
            name, version = stripped.split("==", 1)
            pins[name.strip().lower()] = version.strip()
    return pins


def test_sensitive_local_data_is_excluded_from_git_and_docker_contexts():
    gitignore = _patterns(ROOT / ".gitignore")
    dockerignore = _patterns(ROOT / ".dockerignore")
    required_both = {".data/", "backups/", "coverart-cache/", "secret.key", ".artideck/"}
    required_docker = {"assets/", "tests/", "docs/", ".claude/", ".gemini/"}
    assert required_both <= gitignore
    assert required_both <= dockerignore
    assert required_docker <= dockerignore


def test_requirements_direct_pins_match_requirements_lock():
    direct = _pinned_packages(ROOT / "requirements.txt")
    locked = _pinned_packages(ROOT / "requirements.lock")
    assert direct
    for pkg, version in direct.items():
        assert locked.get(pkg) == version, f"{pkg}: lock={locked.get(pkg)} != direct={version}"
