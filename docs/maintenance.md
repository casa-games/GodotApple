# Maintaining the Apple embedding patch

## Ownership

The source lock pins the official editor and runtime line. The Apple adapter
removes the standalone app entry point, exposes the native surface, forwards
touch and resize events, and registers the display server. Only one embedded
engine instance can own that surface. The host must keep the layer alive until
the engine is finished with it. The C header documents the ownership transfer.

This build disables AccessKit so an embedding application can supply its own
accessibility controls. Confirm the host's VoiceOver behavior on hardware.
A different host may need a different accessibility configuration.

## Upgrade checklist

1. Confirm the upstream archive, independent SHA-256 and Git commit for the
   new stable release. Update [the lock](../config/godot.json) and refresh
   `LICENSE.txt`, `COPYRIGHT.txt` and `AUTHORS.md` from the verified archive.
2. Review the patch and native files together against the corresponding
   upstream changes. Drop patches once upstream support passes the same host
   checks. A conflicting native file intentionally stops extraction.
3. Check [both renderer configurations](../scripts/framework.py). Verify the
   host's Clang declarations against the resulting headers and generated
   bindings against the matching engine API. A matching version number alone
   cannot establish binary compatibility.
4. Run `make test`, `make build`, `make verify` and `make package`. Check a
   fresh build as well as an incremental one. Repeat the package checksum
   verification from the [README](../README.md).
5. Export a new sample pack with the matching editor using clean imports.
   Exercise first frame, tap, cancellation, resizing, background/foreground
   and teardown. Test the simulator and an actual iPhone before claiming
   support for a release. Device linking alone cannot test Metal.
6. Before publication confirm the license for independently authored tooling,
   review upstream attribution and bundled notices, and record the tested
   versions and checksums. Keep test applications and private data out of the
   engine archive.

## Failure boundaries

A slice must be arm64 and contain Mach-O objects for the intended platform.
Symbol checks require both instance functions and all five rendering-layer
functions and reject a standalone `_main` symbol. A changed, missing or extra
source file invalidates the source cache. Each file shipped in the framework
is hashed, including the notices and headers.

Some conditional Godot modules compile to archive members without exported
symbols. The patch configures Apple libtool's final static merge with
`-no_warning_for_no_symbols` and propagates its exit status. The verifier uses
`nm` to enumerate these objects under `symbol_free_objects` in the receipt.
Review count or membership changes after upgrades. Compiler diagnostics,
link errors and all other warnings remain visible. Warnings in SCons logs
fail the build.

Run builds only in a trusted checkout and local cache. The offline checks
guard against accidental drift. For a release, build from an empty directory
on a trusted machine and preserve the receipt with the artifact.
