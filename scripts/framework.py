"""Build and validate both libgodot slices for an iOS host."""
import mmap
import os
import plistlib
import re
import shutil
import subprocess

from source import BUILD, LOCK, VERSION, sha
from toolchain import APPLE, PYTHON

FLAGS = {
    # Leaving RenderingDevice on can choose Mobile on a simulator with no
    # Metal driver. The resulting OpenGL framebuffer fails on first draw.
    "simulator": ["simulator=yes", "rendering_device=no", "metal=no", "opengl3=yes"],
    "device": ["simulator=no", "rendering_device=yes", "metal=yes"],
}
COMMON = ["platform=ios", "arch=arm64", "target=template_release", "library_type=static_library",
          "vulkan=no", "disable_path_overrides=no", "accesskit=no", "angle=no"]
SYMBOLS = {"_libgodot_create_godot_instance", "_libgodot_destroy_godot_instance",
           *(f"_libgodot_ios_{verb}_rendering_layer" for verb in ("create", "initialize", "layout", "start", "stop"))}
LIBRARY = "libgodotkit.a"
FRAMEWORK = "libgodot.xcframework"
HEADERS = ("libgodot.h", "core/extension/gdextension_interface.gen.h")


def library_path(tree, platform):
    suffix = ".simulator" if platform == "simulator" else ""
    return tree / f"bin/libgodot.ios.template_release.arm64{suffix}.a"


def compile_targets(tree, flags, jobs, log, targets=()):
    # An incremental retry could omit a previously warned translation unit.
    failed = tree / ".scons-rejected"
    if failed.exists():
        raise ValueError(f"Previous build reported diagnostics. Move {tree} aside for a fresh compilation.")
    command = [PYTHON, "-IB", "-m", "SCons", *COMMON, *flags, f"-j{jobs}", *targets]
    env = dict(os.environ, BUILD_NAME="custom_build", GIT_CEILING_DIRECTORIES=str(tree.parent))
    for name in ("SCONSFLAGS", "SCONS_LIB_DIR", "GODOT_VERSION_STATUS", "GIT_DIR", "GIT_WORK_TREE"):
        env.pop(name, None)
    with log.open("w") as output:
        result = subprocess.run(command, cwd=tree, env=env, stdout=output, stderr=subprocess.STDOUT)
    diagnostics = [s for s in log.read_text().splitlines() if re.search(r"warning:|error:", s, re.I)]
    if diagnostics:
        failed.touch()
        raise ValueError(f"{len(diagnostics)} diagnostics in {log}. First: {diagnostics[0]}")
    result.check_returncode()


def build(tree, jobs):
    for platform, flags in FLAGS.items():
        log = BUILD / f"{platform}.log"
        print(f"Compiling Godot {VERSION} for iOS {platform}. Log at {log}", flush=True)
        compile_targets(tree, flags, jobs, log)


def probe_metal(tree, jobs):
    """Compile representative device objects without the OpenGL renderer."""
    names = ("platform/ios/display_layer_ios", "platform/ios/libgodot_ios", "platform/ios/display_server_ios",
             "drivers/apple_embedded/display_server_apple_embedded",
             "drivers/apple_embedded/godot_app_delegate_service_apple_embedded",
             "drivers/metal/rendering_context_driver_metal")
    targets = [f"bin/obj/{name}.ios.template_release.arm64.o" for name in names]
    compile_targets(tree, [*FLAGS["device"], "opengl3=no"], jobs, BUILD / "metal-only.log", targets)
    symbols = set()
    for name in targets:
        path = tree / name
        load_commands = subprocess.check_output(["xcrun", "otool", "-l", path], text=True)
        validate_target(load_commands, name, "device")
        symbols.update(subprocess.check_output(["xcrun", "nm", "-u", path], text=True).splitlines())
    if "_OBJC_CLASS_$_CAMetalLayer" not in symbols or any(re.search(r"^_gl[A-Z]|EAGLContext", s) for s in symbols):
        raise ValueError("Unexpected graphics imports in the Metal-only probe")
    print(f"Verified {len(names)} Metal-only device objects. No app linked or executed.")


def assemble(tree, stage):
    command = ["xcodebuild", "-create-xcframework"]
    headers = stage / "headers"
    for file in HEADERS:
        source = tree / ("core/extension/libgodot.h" if file == "libgodot.h" else file)
        (headers / file).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, headers / file)
    for platform in FLAGS:
        archive = stage / platform / LIBRARY
        archive.parent.mkdir()
        shutil.copyfile(library_path(tree, platform), archive)
        command.extend(["-library", archive, "-headers", headers])
    subprocess.run([*command, "-output", stage / FRAMEWORK], check=True)


def validate_symbols(symbols):
    if "_main" in symbols or not SYMBOLS <= symbols:
        raise ValueError(f"Invalid embedded entries: main={'_main' in symbols}, missing={sorted(SYMBOLS - symbols)}")


def validate_plist(info):
    libraries = info["AvailableLibraries"]
    identifiers = {"ios-arm64", "ios-arm64-simulator"}
    if len(libraries) != 2 or {item["LibraryIdentifier"] for item in libraries} != identifiers:
        raise ValueError("Expected exactly one iOS device and one simulator slice")
    for item in libraries:
        variant = "simulator" if item["LibraryIdentifier"].endswith("-simulator") else ""
        if (item["SupportedPlatform"] != "ios" or item["SupportedArchitectures"] != ["arm64"]
                or item.get("SupportedPlatformVariant", "") != variant
                or item["LibraryPath"] != LIBRARY or item["HeadersPath"] != "Headers"):
            raise ValueError(f"Unexpected iOS slice {item}")


def empty_objects(names):
    # nm -gjU prints each object name, its exported symbols and a blank line.
    return re.findall(r"^(.+\.o):\n(?=\n|\Z)", names, re.MULTILINE)


def validate_objects(commands, members, platform):
    """Require one correctly targeted LC_BUILD_VERSION for each archive member."""
    # otool can skip non-Mach-O members. Cross-check the complete ar inventory.
    blocks = re.split(r"^.+\.a\((.+)\):\n", commands, flags=re.MULTILINE)
    if not members or blocks[1::2] != members:
        raise ValueError(f"Missing or unexpected Mach-O members in {platform} archive")
    for name, block in zip(members, blocks[2::2], strict=True):
        validate_target(block, name, platform)


def validate_target(block, name, platform):
    expected = {"platform": {"simulator": "7", "device": "2"}[platform],
                "minos": APPLE["ios"], "sdk": APPLE["ios"]}
    builds = re.findall(r"^ +cmd LC_BUILD_VERSION\n(.*?)(?=^Load command |\Z)", block,
                        flags=re.DOTALL | re.MULTILINE)
    if len(builds) != 1:
        raise ValueError(f"{platform} {name} expected exactly one LC_BUILD_VERSION")
    fields = re.findall(r"^ +(platform|minos|sdk) +(.+)$", builds[0], flags=re.MULTILINE)
    if len(fields) != 3 or dict(fields) != expected:
        raise ValueError(f"{platform} {name} expected {expected}, found {fields}")


def validate_platform(library, platform):
    if subprocess.check_output(["xcrun", "lipo", "-archs", library], text=True).split() != ["arm64"]:
        raise ValueError(f"Unexpected architecture in {library}")
    names = subprocess.check_output(["xcrun", "ar", "-t", library], text=True).splitlines()
    members = [name for name in names if name not in {"__.SYMDEF", "__.SYMDEF SORTED"}]
    commands = subprocess.check_output(["xcrun", "otool", "-l", library], text=True)
    validate_objects(commands, members, platform)
    print(f"Verified {len(members)} {platform} objects for iOS {APPLE['ios']} and matching SDK.")


def validate(tree, framework):
    validate_plist(plistlib.loads((framework / "Info.plist").read_bytes()))
    empty = {}
    for platform in FLAGS:
        folder = framework / ("ios-arm64-simulator" if platform == "simulator" else "ios-arm64")
        library = folder / LIBRARY
        if tree is not None and sha(library) != sha(library_path(tree, platform)):
            raise ValueError(f"{platform} archive differs from the SCons output")
        for file in HEADERS:
            relative = "core/extension/libgodot.h" if file == "libgodot.h" else file
            candidate = folder / "Headers" / file
            if not candidate.is_file() or (tree is not None and sha(tree / relative) != sha(candidate)):
                raise ValueError(f"{platform} header differs from the build: {file}")
        validate_platform(library, platform)
        with library.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
            if data.find(LOCK["revision"].encode()) < 0:
                raise ValueError(f"{platform} binary is missing the pinned engine revision")
        output = subprocess.check_output(["nm", "-gjU", library], text=True)
        validate_symbols(set(output.splitlines()))
        empty[platform] = empty_objects(output)
        print(f"Verified iOS {platform} archive, headers and {len(SYMBOLS)} entry points. "
              f"{len(empty[platform])} objects have no exported symbols.")
    return empty
