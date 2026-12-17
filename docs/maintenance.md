# Maintaining the embedded iOS engine

## Ownership

The source lock pins the official editor and runtime line. The Apple adapter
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

1. Confirm the upstream archive, independent SHA-256 and Git commit for the
   new stable release. Record them under `upstream_sha256` and
   `upstream_revision` in [the lock](../config/godot.json). Review the
   exact delta from that commit to the Casa native branch using
   `git diff <upstream> <native>`. Download the fork tarball by commit,
   verify its contents against Git and record its SHA-256 and commit in
   `sha256` and `revision`. Keep experimental branches out of the lock.
   Update both references in [NOTICE](../NOTICE) and refresh
   `LICENSE.txt`, `COPYRIGHT.txt` and `AUTHORS.md` from the verified archive.
2. Review all patches and native files together against the corresponding
   upstream changes. Drop patches once upstream support passes the same host
   checks. A conflicting native file intentionally stops extraction.
3. Check [both renderer configurations](../scripts/framework.py). Verify the
   host's Clang declarations against the resulting headers and generated
   bindings against the matching engine API. A matching version number alone
   cannot establish binary compatibility.
4. Run `make test` and `make test-abi` with the matching editor. Check a
   fresh build as well as an incremental one using `make build`,
   `make verify-artifact`, `make verify` and `make package`. Repeat the
   package checksum verification from the [README](../README.md).
   Also build the separate [strict editor](../README.md#test-the-bindings-without-legacy-engine-apis)
   and repeat the binding tests with both macOS hosts. Review the retained
   deprecated functions in `tests/abi/run.py` against the updated resolver.
   Run [`make test-gles`](../README.md#check-native-gles-timestamps) against
   the built simulator library. If the pristine engine also returns zero
   across the control, review the upstream fix, retire the fork change
   and keep checking the packaged result.
   Run `make probe-metal` independently when evaluating renderer changes.
5. Export a new sample pack with the matching editor using clean imports.
   Exercise first frame, tap, cancellation, resizing, background/foreground
   and teardown. Test the simulator and an actual iPhone before claiming
   support for a release. Device linking alone cannot test Metal.
6. Before publication compare the [MIT license](../LICENSE) with the archived
   `Notices/GodotApple.txt`. Review upstream attribution and bundled notices.
   Record the tested versions and checksums. Keep test applications and
   private data out of the engine archive.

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
