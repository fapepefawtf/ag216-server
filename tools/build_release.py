#!/usr/bin/env python3
"""Build a source ZIP and dashboard zipapp from an explicit source allowlist."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
TOP = {
    "README.md", "README.en.md", "ИНСТРУКЦИЯ.md", "ПРОВЕРКИ.md", "SECURITY.md",
    "CONTRIBUTING.md", "LICENSE", ".gitignore", "backup.sh", "common.sh",
    "connect.ps1", "install.sh", "setup-debian.sh", "setup-tailscale-boot.sh",
    "start.sh", "status.sh", "stop.sh", "telegram-status-bot.py", "uninstall.sh",
    "update.sh", "tools/build_release.py", ".github/workflows/ci.yml",
    ".github/ISSUE_TEMPLATE/device-compatibility.md",
}
SUB = {
    "dashboard/__main__.py", "dashboard/server.py", "dashboard/state.py",
    "dashboard/ag216_web/__init__.py", "dashboard/ag216_web/app.css",
    "dashboard/ag216_web/app.js", "dashboard/ag216_web/icon.png",
    "dashboard/ag216_web/index.html", "tests/README.md", "tests/test_connect.py",
    "tests/test_dashboard.py", "tests/test_telegram.py", "tests/test_termux.py",
}

def verified_path(relative):
    path = ROOT / relative
    if not path.is_file() or path.is_symlink() or any(
        p.is_symlink() for p in path.parents if p != ROOT and ROOT in p.parents
    ):
        raise ValueError(f"Missing file or symlink: {relative}")
    return path

def build():
    paths = [verified_path(name) for name in sorted(TOP | SUB)]
    DIST.mkdir(exist_ok=True)
    source = DIST / "Android-TV-Server-source.zip"
    with ZipFile(source, "w", compression=ZIP_DEFLATED) as archive:
        for path in paths:
            archive.write(path, "ag216-server/" + path.relative_to(ROOT).as_posix())
    # No generated config, token or cache enters the executable archive.
    with ZipFile(DIST / "ag216-dashboard.pyz", "w", compression=ZIP_DEFLATED) as archive:
        for name in sorted(SUB):
            if name.startswith("dashboard/"):
                archive.write(verified_path(name), name.removeprefix("dashboard/"))
    for name in (source, DIST / "ag216-dashboard.pyz"):
        with ZipFile(name) as archive:
            corrupt = archive.testzip()
            if corrupt:
                raise ValueError(f"Corrupt archive member: {corrupt}")
        print(name.name)

if __name__ == "__main__":
    build()
