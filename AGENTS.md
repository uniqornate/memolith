# Memolith — Agent Instructions

<!-- handoff-standard:v1 -->
## Documentation access model

Owner-only plans, handoff state, and physical-device validation records live
in the private `uniqornate/memolith-docs` repository. Authorized maintainers
clone that repository into the ignored `docs` directory:

```bash
git clone https://github.com/uniqornate/memolith-docs.git docs
```

Never commit the nested private repository or copy its contents into public
history.

## Maintainer handoff lifecycle

When `docs/HANDOFF.md` exists, maintainers must:

1. Inspect existing work (`git status --short` when Git is available); never erase or claim changes you did not create.
2. Read the **CONTROL BLOCK** in `docs/HANDOFF.md`.
3. Read `docs/HANDOFF_PROTOCOL.md`.
4. Reconcile any project plan named below with the control block before editing.
5. Register substantial work with a `W-YYYYMMDD-NN` ID and `IN_PROGRESS` status.
6. Before finishing, run relevant checks, update the control block, and prepend a signed validation entry.

Public contributors without private-doc access must still inspect and preserve
existing changes, follow the project-specific instructions below, and report
their validation in the pull request. `AGENTS.md` is the public canonical
instruction source. `CLAUDE.md` and `GEMINI.md` are provider adapters only.
README files are not instruction authority.

## Project-specific instructions

- Memolith release builds are native. Never reuse a Windows sidecar on macOS,
  reuse an Intel sidecar on Apple Silicon, or cross-compile the packaged
  Python sidecar.
- MemPalace is pinned to `3.6.0`. Do not upgrade it without updating both lock
  files and passing the compatibility contract tests.
- Backend and build validation belongs to the agent. Visual acceptance testing
  belongs to the user unless the user explicitly delegates it.
- Never test indexing, sync, or maintenance writes against the user's real
  palace. Use a temporary home/palace or read-only checks.
- macOS packages are intentionally unsigned and not notarized until that policy
  changes. Never describe them as signed or Gatekeeper-trusted.
- Before a release, run `python scripts/release_preflight.py`, the backend test
  suite, the frontend build, and `cargo check`.
- Physical-Mac continuation follows `docs/MACOS_HANDOFF.md`. Record device,
  architecture, macOS version, commands, and results in `docs/HANDOFF.md`;
  never mark a platform validated from CI alone.
- Keep `package.json`, `src-tauri/tauri.conf.json`, and
  `src-tauri/Cargo.toml` versions identical. A release tag must be `v<version>`.
- Do not commit build products, local palace data, credentials, signing
  material, or Apple account information.
