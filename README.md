# GodotApple

Build Godot as a static iOS library that a native app can host. The app owns
startup and gives Godot a rendering layer. The artifact is a two-slice
`libgodot.xcframework` with C headers. SwiftGodot provides Swift bindings.
SwiftGodotKit hosts the engine in a native view.

Use the same annotated release tag for all three packages. The
[SwiftGodotKit v0.5.0 setup guide](https://github.com/casa-games/SwiftGodotKit/tree/v0.5.0#start-here)
shows how to clone the matching sources. Run `make engine-source` in
that Kit checkout to recover the pinned sibling Godot tree before
building the editor or framework on a new Mac. The command also works
when a newer runtime has replaced this release on the branch.

The native library and [shared macOS editor](docs/editor.md) use the same
Godot commit. The [source lock](config/godot.json) records that commit in
`revision` and the unmodified Godot base in `upstream_revision`. Builds use
these exact commits even as the branches advance.

In the Casa Games Godot fork, `master` mirrors upstream. The `casa/runtime`
branch carries one change on top of the selected base. It initializes
unavailable GLES timestamps to zero once per renderer. Desktop GL can
overwrite them with valid measurements. GodotApple adds the iOS
[embedding adapter](patches/ios-embedding.patch), [native files](native) and
[SDK changes](patches/ios-sdk.patch). [NOTICE](NOTICE) credits the authors.

The upstream base supplies the independent GLES control and the
deprecated-API test host. Keep both source archives or a
[local Godot checkout](docs/maintenance.md#unpublished-candidates) with
both commits. Setup verifies each archive's SHA-256 and embedded commit.
Git and GitHub can produce different compressed bytes for the same commit.

## License

The original code and build tooling in GodotApple use the [MIT License](LICENSE).
[Godot](notices/LICENSE.txt), [SwiftGodotKit](notices/SwiftGodotKit.txt) and
[third-party components](notices/COPYRIGHT.txt) retain their own notices.
The packaged XCFramework includes all of these in `Notices/`, with the
GodotApple license in `GodotApple.txt`.

## Build locally

Use an Apple silicon Mac with Git and the full Xcode installation selected.
The [Apple configuration](config/apple.json) requires macOS 27.3 or newer.
The pinned tools are Xcode 27.3, macOS and iOS SDKs 27.3, Apple Swift 6.4.4,
Python 3.15.3 and uv 0.14.0.
Both the simulator and device builds target iOS 27.3. Run `make doctor` to
check the selected tools and deployment declarations before downloading the
locked source archives and SCons wheel. No app or signing identity is required.

```sh
make restore-uv
make doctor
make test
make build
make verify
```

The defaults are six jobs, `python3.15` and `uv`, with `/opt/homebrew/bin`
first on the search path. Override them with `JOBS=3`, `PYTHON=/path/to/python3.15`
or `UV=/path/to/uv`. The build refreshes its private `build/venv` if the
interpreter changes and syncs the SCons wheel against the hash in
[requirements.txt](requirements.txt). Follow `build/simulator.log` and
`build/device.log` during compilation.

On repeat runs, `make build` checks the complete input record, receipt and
all framework bytes before skipping compilation. A previous revision can
be restored from `build/frameworks/<revision>/<input digest>/`. The script
copies the complete framework and receipt together. APFS can share
unchanged file storage. The cache is local to this checkout. Keep it trusted.
To force fresh compilation without removing a previous output, run
`make rebuild`. Both commands use the same staging paths.

| Output | Contents |
| --- | --- |
| `build/libgodot.xcframework` | Static archives, generated headers and notices |
| `build/libgodot.json` | Input versions, build flags, file hashes and symbol-free object list |
| `build/dist/` | Local ZIP, build receipt and SHA-256 checksums after packaging |

`make verify` works offline against the local build directory. It extracts the
pinned source again, applies the checked patches, compares the cached inputs and
verifies the packaged libraries and headers against the compiler output.
The receipt records the actual macOS version and build separately from the
minimum version. Run `make build` after changing macOS or any other build input
to generate a matching local receipt.

For a quick check of a staged copy on the same toolchain, keep `libgodot.json`
beside the XCFramework and run the following command.

```sh
make verify-artifact FRAMEWORK=/path/to/libgodot.xcframework
```

Both checks validate the receipt, file hashes, entry points and deployment
metadata of every archive member. The quick check skips source extraction
and comparison with the build tree. Use the full check before packaging.

## Check native GLES timestamps

Run `make test-gles` after `make build` with the iOS 27.3 Simulator runtime
installed. First, `make test-fork` compares file contents and executable bits
in the two commit archives. It accepts only the reviewed initialization change
in `drivers/gles3/storage/utilities.cpp`, rejecting even unrelated edits in that file.
The [test](tests/gles_timestamps.py) verifies the local receipt
and sources. It links two small programs against the simulator archive and
runs both in one disposable simulator. The control uses the original Godot
GLES utilities translation unit from the parent archive. The other
program exercises the packaged implementation.

Both programs give new query-sized allocations a sequence spaced one millisecond apart.
The [harness](tests/gles_timestamps.mm) creates a GLES 3 context, constructs
Godot's utilities and exposes each of the three frames' 256 slots to the GPU
timestamp getter. All 768 control slots must show the allocator pattern.
The packaged getter must return zero for each unavailable measurement.
This checks storage initialization independently of scene rendering or
a host's reporting filters. Only the test programs override allocation.
When upstream fixes the issue, [retire the fork](docs/maintenance.md#engine-upgrades).
An upstream-only lock skips the obsolete negative control. The packaged
test still checks the allocator pattern and requires all 768 zeros.

## Check the native API

Use the [shared macOS editor](docs/editor.md) built from the same source
commit as the native runtime. The ABI check works before the iOS build.

```sh
make editor
make test-abi
```

The [probe](tests/abi) exports the editor's C header and interface JSON in a
temporary directory and compiles a GDExtension at `-O0` and `-O2`. One process
looks up every function through the live resolver. Across 36 more headless processes
it checks that `get_reference_count` writes eight bytes, Boolean results write
one byte and adjacent memory stays intact. It also checks up to 100,000
`object_get_class_name` calls per process. Releasing the original name exactly
once should leave zero outstanding references. The deliberate negative control
releases only a copy and must report one outstanding reference per lookup.

These are native macOS contract checks. Run separate Swift and embedded iOS
tests to verify bindings, rendering and host lifecycle.

## Test the bindings without legacy engine APIs

To check the [SwiftGodot migration](https://github.com/migueldeicaza/SwiftGodot/issues/810),
build a separate arm64 macOS editor from the upstream parent in the lock. The first command
builds with `deprecated=no` and runs the native probes. The second repeats the
checks offline after comparing the sources, toolchain and binary digest.

```sh
make strict-editor
make verify-strict
make -s strict-path
```

Use the absolute path from the third command for the second pass of the
Swift binding tests. Use the shared editor for the baseline. This test host uses the archive timestamp adjustment alone. It
leaves the iOS XCFramework, receipt and renderer choices unchanged.

The probe expects the regular editor to resolve every entry in its generated
interface inventory. It expects the strict editor to reject deprecated
functions including the old
construction and class registration calls. The probe checks each expected
lookup diagnostic in a separate process. Even this build retains the deprecated
UTF-8 and UTF-16 string constructors that take a length, so keep the static
import check in SwiftGodot.

See `build/strict/editor.log` for compiler output and `build/strict/editor.json`
for the successful test host receipt. After changing the toolchain or flags,
move `build/strict` aside for a clean rebuild.

## Use the artifact

Build before adding this local package to Xcode. A host can link the
`GodotApple` product from [Package.swift](Package.swift) or stage the framework
into its own binary target. Select one copy of the engine per app. The package
provides the static library. The host provides its Clang module map,
Apple framework dependencies and native startup code.

For a host with a staging script, pass `build/libgodot.xcframework` and keep
`build/libgodot.json` alongside it. Compare the receipt's
`inputs.godot.revision` with the native and editor revision. Reserve
`inputs.godot.upstream_revision` for the independent control. Verify every relative path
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

`make probe-metal` compiles six representative device objects in a separate
build tree with OpenGL disabled. It checks for a Metal layer reference and
unexpected OpenGL imports. It leaves the packaged renderer settings intact.
A complete engine link and a rendered frame on a device are separate checks.

The simulator uses a different renderer. Forcing Mobile in a shared project
can select a driver before the simulator's OpenGL surface is ready. Launch
the host and check the first rendered frame on both platforms. Read the
[maintenance guide](docs/maintenance.md) before updating the engine or
publishing an artifact.

### Simulator Metal feasibility

Run `make probe-simulator-metal` on Apple silicon to check whether the pinned
SDK can compile the iOS layer, embedding adapter and Metal driver together.
The probe applies the usual adapter patches to a temporary extraction, checks
the exact upstream guard and removes that guard there only. It verifies the
simulator platform and SDK on each object, a CAMetalLayer reference and the
absence of OpenGL imports. The full compiler log stays in
`build/simulator-metal.log`.

A successful compile still leaves engine linking, actual shader and pipeline
support, visible frames, interaction tests and hardware comparisons to prove.
The shipping XCFramework, incremental sources and default simulator driver
remain untouched.

Run `make probe-simulator-gpu` for the second question. It asks the Metal
device of a fresh simulated iPhone 15 Pro Max for the available Apple GPU
families. It removes only that simulator on exit. A successful command
reports what it found, including a blocked renderer.

#### Earlier experiment with Godot 4.8 stable

All 15 objects compiled at `6b1d9928d` with SDK and runtime 27.3.
An isolated full simulator link then exposed two unresolved metal-cpp constants, `MTLIOErrorDomain`
and `MTLTensorDomain`. Resolving those with metal-cpp's weak constant
macro allowed an experimental link. The simulator required private heaps.
Godot's `GODOT_MTL_SYNC_MODE=none` selected native hazard tracking and
got past that step. Display initialization still failed. The simulator
reported Apple1 and Apple2 only. The tested Metal driver required Apple4
and relied on cube arrays. Keep the simulator on OpenGL until these
requirements are satisfied or an upstream fallback is independently tested.
The package excludes those experimental SDK and synchronization changes.

## Reproduce the GLES review

Run `make review-gles GODOT_SOURCE=../godot` with both locked commits and
`upstream/master` available locally. The review compares both archives, runs
the Simulator checks and verifies the change in Git. It requires the local
`upstream/master` ref to match `upstream_revision` in the lock. It never
fetches or publishes a branch. See the
[engine review notes](docs/gles-review.md).

If Homebrew has moved past 0.14.0, run `make restore-uv` once on Apple
Silicon. It downloads only the locked Homebrew bottle and checks both the
archive and binary digests. Subsequent make calls prefer this private copy.
Set `UV` to override it explicitly. Delete `build/tools/uv-0.14.0` to resume
PATH lookup. The compiler and toolchain checks remain in force.
