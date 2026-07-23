"""Read-only release and handoff checks for Memolith."""

from __future__ import annotations

import argparse
import json
import platform
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "package.json"
TAURI_CONFIG = ROOT / "src-tauri" / "tauri.conf.json"
CARGO = ROOT / "src-tauri" / "Cargo.toml"
BUILD_LOCK = ROOT / "requirements-build.lock"
REQUIRED_PUBLIC_FILES = (
    ROOT / "AGENTS.md",
    ROOT / "INSTALL_MACOS.md",
    ROOT / ".github" / "workflows" / "macos-release.yml",
    ROOT / "LICENSE",
    ROOT / "THIRD_PARTY_NOTICES.md",
)
PRIVATE_HANDOFF_FILES = (
    ROOT / "docs" / "HANDOFF.md",
    ROOT / "docs" / "HANDOFF_PROTOCOL.md",
    ROOT / "docs" / "INSTALL_MACOS.md",
    ROOT / "docs" / "MACOS_HANDOFF.md",
)


def cargo_version(text: str) -> str:
    package = text.split("[package]", 1)[1].split("[", 1)[0]
    match = re.search(r'^version\s*=\s*"([^"]+)"', package, re.MULTILINE)
    if not match:
        raise ValueError("src-tauri/Cargo.toml package version is missing")
    return match.group(1)


def mempalace_version(text: str) -> str:
    match = re.search(r"^mempalace==([^\\\s]+)", text, re.MULTILINE)
    if not match:
        raise ValueError("requirements-build.lock does not pin MemPalace")
    return match.group(1)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", help="Optional release tag, for example v0.1.1")
    parser.add_argument(
        "--require-macos-tools",
        action="store_true",
        help="Fail unless the native macOS packaging toolchain is available",
    )
    args = parser.parse_args()

    package_data = json.loads(PACKAGE.read_text(encoding="utf-8"))
    tauri_data = json.loads(TAURI_CONFIG.read_text(encoding="utf-8"))
    cargo_text = CARGO.read_text(encoding="utf-8")
    versions = {
        "package.json": package_data["version"],
        "tauri.conf.json": tauri_data["version"],
        "Cargo.toml": cargo_version(cargo_text),
    }
    identity = {
        "package.json": package_data["name"],
        "tauri product": tauri_data["productName"],
        "tauri identifier": tauri_data["identifier"],
        "Cargo package": re.search(
            r'^name\s*=\s*"([^"]+)"',
            cargo_text.split("[package]", 1)[1].split("[", 1)[0],
            re.MULTILINE,
        ).group(1),
        "Cargo library": re.search(
            r'^name\s*=\s*"([^"]+)"',
            cargo_text.split("[lib]", 1)[1].split("[", 1)[0],
            re.MULTILINE,
        ).group(1),
    }
    expected_identity = {
        "package.json": "memolith",
        "tauri product": "Memolith",
        "tauri identifier": "com.erayg.memolith",
        "Cargo package": "memolith",
        "Cargo library": "memolith_lib",
    }
    errors: list[str] = []
    if len(set(versions.values())) != 1:
        errors.append(f"Application versions do not match: {versions}")
    if identity != expected_identity:
        errors.append(f"Application identity does not match Memolith: {identity}")

    version = next(iter(versions.values()))
    if args.tag and args.tag != f"v{version}":
        errors.append(f"Release tag {args.tag!r} must be v{version}")

    for path in REQUIRED_PUBLIC_FILES:
        if not path.is_file():
            errors.append(f"Required release file is missing: {path.relative_to(ROOT)}")

    private_handoff_present = (ROOT / "docs" / ".git").exists()
    if private_handoff_present:
        for path in PRIVATE_HANDOFF_FILES:
            if not path.is_file():
                errors.append(
                    f"Private handoff checkout is incomplete: {path.relative_to(ROOT)}"
                )

    tools = {
        name: shutil.which(name)
        for name in ("node", "npm", "cargo", "rustc", "uv", "python3", "xcodebuild")
    }
    if args.require_macos_tools:
        if platform.system() != "Darwin":
            errors.append("--require-macos-tools must run on macOS")
        for name in ("node", "npm", "cargo", "rustc", "uv", "python3", "xcodebuild"):
            if not tools[name]:
                errors.append(f"Required macOS build tool is missing: {name}")

    report = {
        "ok": not errors,
        "platform": {
            "system": platform.system(),
            "machine": platform.machine(),
            "release": platform.release(),
        },
        "application_versions": versions,
        "application_identity": identity,
        "mempalace": mempalace_version(BUILD_LOCK.read_text(encoding="utf-8")),
        "private_handoff_checkout": private_handoff_present,
        "tools": tools,
        "errors": errors,
    }
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
