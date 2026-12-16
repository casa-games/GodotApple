// swift-tools-version: 6.4.4
import PackageDescription

// Build the local XCFramework with make build before resolving this package.
// Hosts supply the libgodot Clang module map and their own app entry point.
let package = Package(
    name: "GodotApple",
    platforms: [.iOS("27.3")],
    products: [.library(name: "GodotApple", targets: ["ios_libgodot"])],
    targets: [.binaryTarget(name: "ios_libgodot", path: "build/libgodot.xcframework")]
)
