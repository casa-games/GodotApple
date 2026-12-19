# Shared editor

Run `make editor` on Apple Silicon to compile a macOS editor from the embedded engine's archive. Both use `revision` in the [source lock](../config/godot.json). The editor uses the source before applying the iOS host adapter. Each revision gets its own directory under `build/editors`. Any number of sibling games can use this checkout.

- Use `python3.15 -IB scripts/editor.py path` to print the selected executable without starting it.
- Use `make editor-check` to verify flags, source identity, local binary digest and reported version offline.
- Set GODOT_BIN only to another copy of the same verified binary. A full revision is recorded alongside the abbreviated version printed by Godot.

The first build installs pinned tools and checks the archive digest and Git comment. Setup rechecks the compiler and SDK identity, then reuses a matching binary. A per-revision lock serializes setup. A failed compilation leaves no successful receipt. If the source cache was edited, move the affected revision directory aside and rerun setup. Back up the previous release and source lock before advancing. For a local, unpublished revision, keep a copy of its verified source archive along with the candidate workspace.
