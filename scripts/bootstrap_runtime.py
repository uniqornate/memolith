"""Create the project-local development runtime from the hash-locked graph."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / ".runtime"
LOCK = ROOT / "requirements.lock"


def runtime_python() -> Path:
    return RUNTIME / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def run(command: list[str]) -> None:
    subprocess.run(command, cwd=ROOT, check=True)


def main() -> int:
    uv = shutil.which("uv")
    if not uv:
        print("uv is required to create Memolith's isolated development runtime.", file=sys.stderr)
        return 2

    python = runtime_python()
    if not python.is_file():
        run([uv, "venv", str(RUNTIME), "--python", "3.12"])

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
    version = subprocess.check_output(
        [str(python), "-c", "import importlib.metadata as m; print(m.version('mempalace'))"],
        text=True,
    ).strip()
    print(f"Memolith development runtime is ready (MemPalace {version}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
