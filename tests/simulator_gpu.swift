// A simulator accepts many Metal commands while missing features Godot needs.
// Do not attempt unsupported allocations to establish whether they work.
import Metal

guard let device = MTLCreateSystemDefaultDevice() else {
    fatalError("No simulator Metal device")
}
let families: [MTLGPUFamily] = [.apple1, .apple2, .apple3, .apple4, .apple5, .apple6, .apple7, .apple8, .apple9]
let available = families.filter { device.supportsFamily($0) }.map { $0.rawValue }
print("Simulator GPU:", device.name, "reported Apple families:", available)
let supported = device.supportsFamily(.apple4)
print(supported ? "Apple4 available. Engine and frame tests still required."
                : "Blocked. The pinned Godot Metal renderer needs Apple4 or later.")
