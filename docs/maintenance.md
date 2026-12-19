# Maintaining the embedded iOS engine

## Ownership

The [source lock](../config/godot.json) pins the shared editor and runtime
to the same commit. The Apple adapter
removes the standalone app entry point, exposes the native surface, forwards
touch and resize events, and registers the display server. Only one embedded
engine instance can own that surface. The host must keep the layer alive until
the engine is finished with it. The C header documents the ownership transfer.

This build disables AccessKit so an embedding application can supply its own
accessibility controls. Confirm the host's VoiceOver behavior on hardware.
A different host may need a different accessibility configuration.

## Toolchain upgrades

1. Update [the host and SDK versions](../config/apple.json) and
   [SwiftPM declarations](../Package.swift) together. The `macos` field sets
   the minimum host and ABI probe target. Keep the SDK version independent.
   An OS patch alone does not require a new minimum. Set the iOS floor to the selected
   iOS SDK version for both simulator and device.
2. Update all six targets in [the SDK patch](../patches/ios-sdk.patch).
   SCons uses separate flags for assembly and C/C++ on each platform.
   Embedded Swift uses two target triples. Changing the SwiftPM manifest
   alone leaves the deployment target of compiled archive members unchanged.
3. Refresh [the SCons version and wheel hash](../requirements.txt) from the
   verified wheel. Run `make doctor` to check the installed tools and all
   declarations. The receipt includes SDK build identifiers, compiler versions,
   Python and uv executable hashes, and the configuration in `inputs.apple`.
   The observed `inputs.os_version` and `inputs.os_build` identify the build host.
4. Rebuild both slices and repeat the checks below. A stale interpreter in
   `build/venv` triggers environment recreation. A linked or unrecognized
   environment stops the build so the owner can inspect it first.

## Engine upgrades

Keep `master` in `casa-games/godot` as a clean mirror of upstream. Prepare
`casa/runtime` on the selected upstream commit in an isolated checkout.
While the GLES fix is needed, replay it as a single child of that commit.
Keep earlier pinned commits reachable for rollback. Leave
`fix/gles3-gpu-timestamps` in place for
[upstream PR #126685](https://github.com/godotengine/godot/pull/126685).

1. Record the full upstream commit and SHA-256 of the exact archive used in
   `upstream_revision` and `upstream_sha256` in [the lock](../config/godot.json).
   Record the matching native commit, archive SHA-256 and actual engine
   version in `revision`, `sha256` and `version`. While carrying the fix,
   `repository` is `casa-games/godot`. Compare the commits with
   `git diff <upstream> <native>`. The archives must agree on every path,
   executable bit and file byte except for the exact GLES initialization
   change. Refresh the source links in [NOTICE](../NOTICE) and copy the
   three upstream notice files from the verified native archive.
2. Review all patches and native files together against the corresponding
   upstream changes. Drop patches once upstream support passes the same host
   checks. A conflicting native file intentionally stops extraction.
3. Check [both renderer configurations](../scripts/framework.py). Verify the
   host's Clang declarations against the resulting headers and generated
   bindings against the matching engine API. A matching version number alone
   cannot establish binary compatibility.
4. Run `make test`, `make editor` and `make test-abi`. Check a fresh build
   with `make rebuild` and cache reuse with `make build`. Run
   `make verify-artifact`, `make verify` and `make package`. Repeat the
   package checksum verification from the [README](../README.md).
   Also build the separate [strict editor](../README.md#test-the-bindings-without-legacy-engine-apis)
   and repeat the binding tests with both macOS hosts. Review the retained
   deprecated functions in `tests/abi/run.py` against the updated resolver.
   Run [`make test-gles`](../README.md#check-native-gles-timestamps) against
   the built simulator library. If the pristine engine also returns zero
   across the control, review the upstream change. To retire the fix, set
   `repository` to `godotengine/godot` and make both revision and digest
   pairs identical. Rebuild and require the packaged getter to return zero
   for every tested slot. A matching revision alone cannot prove the fix.
   Run `make probe-metal` independently when evaluating renderer changes.
5. Export a new sample pack with the matching editor using clean imports.
   Exercise first frame, tap, cancellation, resizing, background/foreground
   and teardown. Test the simulator and an actual iPhone before claiming
   support for a release. Device linking alone cannot test Metal.
6. Before publication compare the [MIT license](../LICENSE) with the archived
   `Notices/GodotApple.txt`. Review upstream attribution and bundled notices.
   Record the tested versions and checksums. Keep test applications and
   private data out of the engine archive.

### Unpublished candidates

When a pinned tarball is missing, setup and offline checks try the sibling
`../godot` checkout first. Set `GODOT_SOURCE` to select another local checkout.
The recovery command disables lazy Git fetches. It accepts only the exact
locked SHA-256 and Git commit comment. Online setup falls back to Codeload
when Git cannot supply those bytes. Offline checks stop on a mismatch.
An existing corrupt archive remains a verification error offline.

To create a candidate lock using Git archives, run the following from a
fresh GodotApple checkout with `REV` set to the full commit ID and `ENGINE`
set to the local Godot checkout. Repeat for the upstream base when it
differs from the runtime.

```sh
mkdir -p build
git -C "$ENGINE" archive --format=tar.gz --prefix="godot-$REV/" \
  --output="$PWD/build/godot-$REV.tar.gz" "$REV"
shasum -a 256 "build/godot-$REV.tar.gz"
```

Use the digest of the actual compressed bytes in the candidate lock. Preserve
those archives for offline use. A Codeload tarball can have different bytes
for the same Git tree. Recheck both the digest and contents before changing
archive providers. No build publishes Git objects or generated artifacts.

### Cache scope

The framework cache key includes both source revisions and checksums, Apple
patches, native files, compiler and SDK identity, flags, wheel requirements,
native build scripts and notices. The editor has its own cache. A damaged
staged archive is restored from a matching verified entry when available.
A bad cache entry cannot replace a working stage. A cache miss can reuse
SCons objects only after comparing the corresponding source tree. The full
offline checks and GLES probes require that tree and both locked archives.
Keep these when preserving a reproducible local build. Use `make rebuild`
if the incremental tree has been removed.

## Apple API checks

- Attach the rendering layer before the view joins a window. Check the
  initial layer scale and verify the view uses its own window scene's screen
  after attachment. Test rotation, scene resizing and system theme changes.
- Interrupt audio and confirm the driver stops. Check that a resume
  recommendation and successful session reactivation are both required
  before the interruption handler restarts audio.
- Try a malformed URL and a valid URL with no handler. Missing schemes fail
  immediately. A successful synchronous return means the request was sent
  to UIKit. Asynchronous failure logs a diagnostic without the URL.

## Failure boundaries

A slice must be arm64. The verifier compares the entire `ar` member list
with the objects reported by `otool` and requires one `LC_BUILD_VERSION`
per member for the intended platform, deployment floor and SDK.
Symbol checks require both instance functions and all five rendering-layer
functions and reject a standalone `_main` symbol. A changed, missing or extra
source file invalidates the source cache. Each file shipped in the framework
is hashed, including the notices and headers.

Some conditional Godot modules compile to archive members without exported
symbols. The patch configures Apple libtool's final static merge with
`-no_warning_for_no_symbols` and propagates its exit status. The verifier uses
`nm` to enumerate these objects under `symbol_free_objects` in the receipt.
Review count or membership changes after upgrades. Compiler diagnostics,
link errors and all other warnings remain visible. A warning or error in
the SCons log marks that build tree with `.scons-rejected`. Inspect the log,
fix the cause and move the rejected tree aside before rebuilding. This keeps
an incremental retry from skipping the file that produced the diagnostic.

Run builds only in a trusted checkout and local cache. The offline checks
guard against accidental drift. For a release, build from an empty directory
on a trusted machine and preserve the receipt with the artifact.
