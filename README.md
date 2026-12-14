# GodotApple

Build Godot as a static iOS library that a native app can host. The app owns
startup and gives Godot a rendering layer. The artifact is a two-slice
`libgodot.xcframework` with C headers. SwiftGodot provides Swift bindings.
SwiftGodotKit hosts the engine in a native view.

This repository starts from the [official Godot source archive](https://github.com/godotengine/godot-builds/releases/tag/4.8-stable).
The [version lock](config/godot.json) records the archive checksum and engine
revision. The Apple changes live in [one patch](patches/ios-embedding.patch)
and [five native files](native). [NOTICE](NOTICE) credits the original authors.

## Build locally

Use an Apple Silicon Mac with the full Xcode installation selected, both iOS
SDKs, Git, Python 3.11 or newer, and uv. The initial build downloads the locked
source archive and an SCons wheel. No application, signing identity or external
checkout is required.

```sh
make test
make build
make verify
```

Set `JOBS=3` to reduce parallel compilation or `PYTHON=python3.14` to select a
Python executable. The default is six jobs and `python3`. SCons runs from
`build/venv` with the wheel hash in [requirements.txt](requirements.txt).
A fresh machine can take several minutes to compile both slices. Follow
`build/simulator.log` and `build/device.log` for progress.

| Output | Contents |
| --- | --- |
| `build/libgodot.xcframework` | Static archives, generated headers and notices |
| `build/libgodot.json` | Input versions, build flags, file hashes and symbol-free object list |
| `build/dist/` | Local ZIP, build receipt and SHA-256 checksums after packaging |

`make verify` works offline against the local build directory. It extracts the
pinned source again, applies the adapter, compares the cached inputs, checks
the build receipt and verifies each packaged library against the compiler
output. Run `make build` after an input change. A fresh checkout provides a
clean build if a local cache fails verification.

## Check the native API

Run this optional test on Apple silicon with the [official macOS editor](https://github.com/godotengine/godot-builds/releases/tag/4.8-stable)
matching [the engine lock](config/godot.json). It works before the iOS build.

```sh
make test-abi GODOT_BIN=/Applications/Godot.app/Contents/MacOS/Godot
```

The [probe](tests/abi) generates the editor's C header in a temporary directory
and compiles a GDExtension at `-O0` and `-O2`. Across 36 fresh headless processes
it checks that `get_reference_count` writes eight bytes, Boolean results write
one byte and adjacent memory stays intact. It also checks up to 100,000
`object_get_class_name` calls per process. Releasing the original name exactly
once should leave zero outstanding references. The deliberate negative control
releases only a copy and must report one outstanding reference per lookup.

These are native macOS contract checks. Run separate Swift and embedded iOS
tests to verify bindings, rendering and host lifecycle.

## Use the artifact

Build before adding this local package to Xcode. A host can link the
`GodotApple` product from [Package.swift](Package.swift) or stage the framework
into its own binary target. Select one copy of the engine per app. The package
provides the static library. The host provides its Clang module map,
Apple framework dependencies and native startup code.

For a host with a staging script, pass `build/libgodot.xcframework` and keep
`build/libgodot.json` alongside it. Compare the receipt's
`inputs.godot.revision` to the editor revision and verify every relative path
and SHA-256 in `files` before replacing a working runtime. The receipt detects
drift. A release consumer also needs a trusted checksum for the download.

## Local distribution

```sh
make package
(cd build/dist && shasum -a 256 -c SHA256SUMS)
swift package compute-checksum build/dist/libgodot-ios.xcframework.zip
```

Packaging rechecks the local build and produces a ZIP rooted at
`libgodot.xcframework`. Entries use stable order, timestamps and permissions.
The SwiftPM checksum should match the ZIP entry in `SHA256SUMS`. Independent
compiler builds may differ byte for byte. Nothing is uploaded. Use a new
immutable release URL and checksum for each future payload.

## Compatibility

| Target | Architecture | Renderer |
| --- | --- | --- |
| iOS device | arm64 | Metal with RenderingDevice enabled |
| iOS Simulator | arm64 | OpenGL ES with Metal and RenderingDevice disabled |

The simulator uses a different renderer. Forcing Mobile in a shared project
can select a driver before the simulator's OpenGL surface is ready. Launch
the host and check the first rendered frame on both platforms. Read the
[maintenance guide](docs/maintenance.md) before updating the engine or
publishing an artifact.
