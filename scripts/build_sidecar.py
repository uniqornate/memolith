"""Build the platform-native, application-managed Memolith sidecar."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD_ROOT = ROOT / ".sidecar-build"
VENV = BUILD_ROOT / "venv"
DIST = ROOT / "sidecar-dist"
LOCK = ROOT / "requirements-build.lock"


def venv_python() -> Path:
    return VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def run(command: list[str]) -> None:
    subprocess.run(command, cwd=ROOT, check=True)


def main() -> int:
    uv = shutil.which("uv")
    if not uv:
        print("uv is required to build the Memolith sidecar.", file=sys.stderr)
        return 2

    python = venv_python()
    if not python.is_file():
        BUILD_ROOT.mkdir(parents=True, exist_ok=True)
        run([uv, "venv", str(VENV), "--python", "3.12"])
    run(
        [
            uv,
            "pip",
            "install",
            "--python",
            str(python),
            "--require-hashes",
            "-r",
            str(LOCK),
        ]
    )

    command = [
        str(python),
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
    ]
    # Windows needs the windowed bootloader to prevent a console from appearing.
    # On macOS, --noconsole also creates an app wrapper, which is not a valid
    # Tauri sidecar layout.
    if os.name == "nt":
        command.append("--noconsole")
    command.extend(
        [
            "--name",
            "memolith-sidecar",
            "--distpath",
            str(DIST),
            "--workpath",
            str(BUILD_ROOT / "work"),
            "--specpath",
            str(BUILD_ROOT),
            "--paths",
            str(ROOT / "sidecar"),
            "--collect-all",
            "mempalace",
            "--collect-all",
            "chromadb",
            "--collect-all",
            "onnxruntime",
            "--collect-all",
            "tokenizers",
            "--collect-all",
            "antigravity_history",
            "--copy-metadata",
            "mempalace",
            "--hidden-import",
            "cache_utils",
            "--hidden-import",
            "conversation_reader",
            "--hidden-import",
            "graph_builder",
            "--hidden-import",
            "maintenance",
            "--hidden-import",
            "mempalace_compat",
            "--hidden-import",
            "retrieval",
            "--hidden-import",
            "source_metadata",
            "--hidden-import",
            "stats_builder",
            "--hidden-import",
            "sync_manager",
            str(ROOT / "sidecar" / "entrypoint.py"),
        ]
    )
    run(command)
    executable = DIST / "memolith-sidecar" / (
        "memolith-sidecar.exe" if os.name == "nt" else "memolith-sidecar"
    )
    if not executable.is_file():
        print(f"Sidecar build did not produce {executable}", file=sys.stderr)
        return 1
    print(f"Memolith sidecar built at {executable}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
