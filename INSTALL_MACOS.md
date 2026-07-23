# Installing Memolith on macOS

Memolith is distributed from GitHub Releases rather than the App Store. Current
packages are unsigned and not notarized.

## Choose the package

- Apple Silicon (`M1`, `M2`, `M3`, `M4`, or newer):
  `Memolith_<version>_macOS_Apple-Silicon.dmg`
- Intel Mac: `Memolith_<version>_macOS_Intel.dmg`

Open the DMG and drag `Memolith` into `Applications`.

## Approve the first launch

1. In Finder, open `Applications`.
2. Control-click `Memolith`, select **Open**, then confirm **Open**.
3. If macOS still blocks it, open **System Settings → Privacy & Security** and
   select **Open Anyway** for Memolith.

For an advanced fallback, remove only Memolith's downloaded-file quarantine
attribute:

```bash
xattr -dr com.apple.quarantine /Applications/Memolith.app
```

Do not use that command on a broader directory.

## Data-access permissions

Memolith searches only local sources the user approves. macOS may ask for access
to protected folders. Grant the narrowest permission that contains the chat
archives or IDE sessions you want to import. If a selected source is under a
protected location and remains unreadable, add Memolith under:

**System Settings → Privacy & Security → Full Disk Access**

Full Disk Access is not expected to be necessary for every user and should not
be requested before a narrower folder permission has failed.

## Updating

Quit Memolith, download the newer DMG for the same architecture, and replace the
existing app in `Applications`. The memory palace lives in the user's home
directory and is not stored inside the application bundle.

## Security note

Unsigned builds cannot provide Apple notarization or publisher identity. Verify
that the download came from the project's GitHub Releases page. Each DMG has a
matching `.sha256` file. From the download directory, verify it with:

```bash
shasum -a 256 -c Memolith_<version>_macOS_<architecture>.dmg.sha256
```

A successful check confirms the file matches the artifact published by the
workflow; it does not replace code signing or notarization.
