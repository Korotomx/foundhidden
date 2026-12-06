#!/usr/bin/env python3
"""Deterministic pre-commit / pre-push checks for the standalone project.

The vault repository also contains notes, so these checks only run when the
staged or pushed files touch ``Scripts/allrgb-standalone``. Pre-commit runs
ruff on changed Python, ``node --check`` on changed JavaScript, and the test
modules affected by the change. Pre-push runs the full suite.

Usage:
    python3 scripts/git_checks.py --pre-commit
    python3 scripts/git_checks.py --pre-push
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
REQUIRED_MODULES = "import numpy, scipy, PIL, flask"
SPECIAL_TESTS = {
    "cli.py": {"tests.test_cli", "tests.test_progress", "tests.test_naming"},
    "web/server.py": {"tests.test_web"},
    "web/jobs.py": {"tests.test_web"},
}


def run(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=str(cwd or PROJECT), text=True)


def capture(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=str(cwd or PROJECT), capture_output=True, text=True)


def repo_root() -> Path:
    result = capture(["git", "rev-parse", "--show-toplevel"])
    if result.returncode != 0:
        sys.exit("not inside a git repository")
    return Path(result.stdout.strip())


def project_prefix(root: Path) -> Path:
    try:
        return PROJECT.relative_to(root)
    except ValueError:
        return Path(".")


def changed_files(root: Path, mode: str) -> list[str]:
    if mode == "pre-commit":
        cmd = ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"]
    else:
        upstream = capture(["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"])
        if upstream.returncode == 0 and upstream.stdout.strip():
            cmd = ["git", "diff", "--name-only", f"{upstream.stdout.strip()}...HEAD"]
        else:
            cmd = ["git", "diff", "--name-only", "HEAD~1...HEAD"]
    result = capture(cmd, cwd=root)
    if result.returncode != 0:
        # A missing HEAD~1 on the first commit: check everything the index has.
        result = capture(["git", "ls-files"], cwd=root)
    return [line for line in result.stdout.splitlines() if line.strip()]


def touches_project(files: list[str], prefix: Path) -> list[str]:
    if prefix == Path("."):
        return files
    marker = prefix.as_posix().rstrip("/") + "/"
    return [f for f in files if f == prefix.as_posix() or f.startswith(marker)]


def find_python() -> str:
    candidates = []
    for name in ("FOUNDHIDDEN_PYTHON", "JESEN_PYTHON"):
        value = os.environ.get(name)
        if value:
            candidates.append(Path(value))
    candidates.extend([
        PROJECT / ".venv" / "Scripts" / "python.exe",
        PROJECT / ".venv" / "bin" / "python",
        Path.home() / "dl_env" / "bin" / "python",
    ])
    which = shutil.which("python3") or shutil.which("python")
    if which:
        candidates.append(Path(which))
    for candidate in candidates:
        if not candidate.is_file():
            continue
        check = capture([str(candidate), "-c", REQUIRED_MODULES], cwd=PROJECT)
        if check.returncode == 0:
            return str(candidate)
    return sys.executable


def find_ruff() -> str | None:
    local = PROJECT / ".venv" / "bin" / "ruff"
    if local.is_file():
        return str(local)
    return shutil.which("ruff")


def relative_to_project(files: list[str], root: Path) -> list[Path]:
    result = []
    for name in files:
        path = root / name
        try:
            result.append(path.relative_to(PROJECT))
        except ValueError:
            continue
    return result


def affected_tests(changed: list[Path]) -> tuple[list[str], bool]:
    modules: set[str] = set()
    needs_full = False
    test_dir = PROJECT / "tests"
    for path in changed:
        if path.suffix == ".py" and path.parts[:1] == ("tests",) and path.name.startswith("test_"):
            modules.add("tests." + path.stem)
        elif path.suffix == ".py" and path.parts[:1] == ("allrgb",):
            file_modules: set[str] = set()
            key = path.as_posix()
            file_modules.update(SPECIAL_TESTS.get(key, set()))
            file_modules.update(SPECIAL_TESTS.get(path.name, set()))
            for candidate in test_dir.glob("test_*.py"):
                text = candidate.read_text(encoding="utf-8", errors="ignore")
                if path.stem in text:
                    file_modules.add("tests." + candidate.stem)
            mapped = test_dir / f"test_{path.stem}.py"
            if mapped.is_file():
                file_modules.add("tests." + mapped.stem)
            modules.update(file_modules)
            if not file_modules:
                needs_full = True
        elif path.name == "pyproject.toml":
            needs_full = True
    return sorted(modules), needs_full


def check_python(files: list[Path]) -> bool:
    pyfiles = [f for f in files if f.suffix == ".py"]
    if not pyfiles:
        return True
    ruff = find_ruff()
    if not ruff:
        print("! ruff is not installed; skipping Python lint")
        return True
    print(f"▶ ruff check ({len(pyfiles)} file{'s' if len(pyfiles) != 1 else ''})")
    result = run([ruff, "check", *map(str, pyfiles)])
    return result.returncode == 0


def check_javascript(files: list[Path]) -> bool:
    jsfiles = [f for f in files if f.suffix == ".js"]
    if not jsfiles:
        return True
    node = shutil.which("node")
    if not node:
        print("! node is not installed; skipping JavaScript syntax check")
        return True
    ok = True
    for path in jsfiles:
        print(f"▶ node --check {path}")
        if run([node, "--check", str(path)]).returncode != 0:
            ok = False
    return ok


def run_tests(python: str, modules: list[str], full: bool) -> bool:
    if full:
        print("▶ full test suite")
        cmd = [python, "-m", "unittest", "discover", "-s", "tests", "-v"]
    elif modules:
        print(f"▶ affected tests: {' '.join(modules)}")
        cmd = [python, "-m", "unittest", *modules, "-v"]
    else:
        return True
    env = os.environ.copy()
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(PROJECT) + (os.pathsep + existing if existing else "")
    return subprocess.run(cmd, cwd=str(PROJECT), env=env).returncode == 0


def main(argv: list[str]) -> int:
    mode = "pre-commit"
    if "--pre-push" in argv:
        mode = "pre-push"
    elif "--pre-commit" not in argv:
        sys.exit("expected --pre-commit or --pre-push")

    root = repo_root()
    files = changed_files(root, mode)
    touched = touches_project(files, project_prefix(root))
    if not touched:
        print(f"{mode}: no FoundHidden changes; skipping")
        return 0

    changed = relative_to_project(touched, root)
    if not check_python(changed):
        return 1
    if not check_javascript(changed):
        return 1

    python = find_python()
    if mode == "pre-push":
        return 0 if run_tests(python, [], full=True) else 1
    modules, full = affected_tests(changed)
    return 0 if run_tests(python, modules, full) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
