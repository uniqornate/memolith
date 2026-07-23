<p align="center">
  <img src="public/memolith-logo.png" alt="Memolith logo" width="180">
</p>

<h1 align="center">Memolith</h1>

Memolith is a local desktop interface for searching and revisiting AI coding
conversations. Its memory engine is based on
[MemPalace](https://github.com/MemPalace/mempalace).

## Install

Release installers are self-contained. End users do not need Python, Node.js,
Rust, or MemPalace:

- Windows: `.exe` (NSIS) or `.msi`
- macOS: separate unsigned `.dmg` packages for Apple Silicon and Intel
- Linux: the package produced for the target distribution

The application starts its own packaged local sidecar and stores the memory
palace in the user's home directory.

The current macOS packages are distributed directly through GitHub Releases,
outside the App Store. They are not signed or notarized, so the first launch
requires explicit approval in macOS. See
[the macOS installation guide](INSTALL_MACOS.md).

## Development

Prerequisites: Node.js, Rust, Python, and
[uv](https://docs.astral.sh/uv/).

On Windows, double-click `run.bat`. It creates an isolated project runtime from
the hash-locked dependency file, starts Vite on port `2437`, launches Tauri, and
starts the local sidecar.

Equivalent commands:

```powershell
python scripts/bootstrap_runtime.py
npm install
npm run tauri dev
```

The development runtime is written to `.runtime`; Memolith never installs or
upgrades the machine's global MemPalace package.

## Release builds

The sidecar must be built for each target operating system and architecture.
Do not copy a sidecar between platforms.

```powershell
npm install
python scripts/build_sidecar.py
npm run tauri build
```

Or run both build stages:

```powershell
npm run build:desktop
```

The first command creates a native, application-managed sidecar under
`sidecar-dist/memolith-sidecar`. Tauri embeds that directory into the installer.
Dependencies are resolved from `requirements-build.lock` with required hashes.

Tagged releases (`v<package-version>`) run
`.github/workflows/macos-release.yml`. Apple Silicon and Intel are built on
their matching GitHub-hosted Mac runners. A manually dispatched workflow
creates downloadable CI artifacts without publishing a GitHub Release; a tag
publishes both DMGs as a prerelease until physical-device validation is signed
off.

## MemPalace compatibility

Memolith currently requires exactly MemPalace `3.6.0`. Runtime health reports
both installed and required versions. All direct and private MemPalace
integration points are isolated in `sidecar/mempalace_compat.py` and protected
by backend contract tests.

When an existing palace needs metadata or low-value tool-output maintenance,
Memolith first prepares a dry-run plan. Changes require explicit confirmation
and a verified local backup is created before any write.

## Backend checks

```powershell
.\.runtime\Scripts\python.exe -m unittest discover -s sidecar/tests -v
npm run build
cd src-tauri
cargo check
```

Visual validation is intentionally separate from these backend and build
checks.

## Continuing on another machine

Public contributors can clone this repository and follow `AGENTS.md`.
Maintainer-only plans, handoff state, and physical-device validation records
live in the private `uniqornate/memolith-docs` repository. Authorized
maintainers clone it into the ignored `docs` directory:

```bash
git clone https://github.com/uniqornate/memolith-docs.git docs
```

## License and attribution

Memolith is released under the [MIT License](LICENSE). Its memory engine is
based on the MIT-licensed
[MemPalace](https://github.com/MemPalace/mempalace); see
[third-party notices](THIRD_PARTY_NOTICES.md).
