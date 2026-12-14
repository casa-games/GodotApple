"""Build and validate both libgodot slices for an iOS host."""
import mmap
import plistlib
import re
import shutil
import subprocess

from source import BUILD, LOCK, VERSION, sha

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


def build(tree, jobs):
    for platform, flags in FLAGS.items():
        log = BUILD / f"{platform}.log"
        print(f"Compiling Godot {VERSION} for iOS {platform}. Log at {log}", flush=True)
        command = [BUILD / "venv/bin/python", "-IB", "-m", "SCons", *COMMON, *flags, f"-j{jobs}"]
        with log.open("w") as output:
            subprocess.run(command, cwd=tree, stdout=output, stderr=subprocess.STDOUT, check=True)
        diagnostics = [s for s in log.read_text().splitlines() if "warning:" in s.lower()]
        if diagnostics:
            raise ValueError(f"{len(diagnostics)} warnings in {log}. First warning: {diagnostics[0]}")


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


def validate_platform(library, platform):
    # Both archives are arm64. Inspect Mach-O platforms, not just the plist.
    if subprocess.check_output(["xcrun", "lipo", "-archs", library], text=True).split() != ["arm64"]:
        raise ValueError(f"Unexpected architecture in {library}")
    commands = subprocess.check_output(["xcrun", "otool", "-l", library], text=True)
    platforms = set(re.findall(r"^ +platform +([0-9]+)$", commands, re.MULTILINE))
    # Mach-O loader.h PLATFORM_IOSSIMULATOR and PLATFORM_IOS.
    if platforms != ({"7"} if platform == "simulator" else {"2"}):
        raise ValueError(f"{platform} archive has incorrect Mach-O platforms: {platforms}")


def validate(tree, framework):
    validate_plist(plistlib.loads((framework / "Info.plist").read_bytes()))
    empty = {}
    for platform in FLAGS:
        folder = framework / ("ios-arm64-simulator" if platform == "simulator" else "ios-arm64")
        library = folder / LIBRARY
        if sha(library) != sha(library_path(tree, platform)):
            raise ValueError(f"{platform} archive differs from the SCons output")
        for file in HEADERS:
            header = tree / ("core/extension/libgodot.h" if file == "libgodot.h" else file)
            if sha(header) != sha(folder / "Headers" / file):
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
