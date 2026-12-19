# GLES timestamps · local review

The [source lock](../config/godot.json) identifies the runtime and editor
commit (`revision`) and its upstream control (`upstream_revision`).
The one-file change on `casa/runtime` carries the
[original GodotApple patch](https://github.com/casa-games/GodotApple/commit/d7a8e68446eb112ad3df35feed7b513e59c0d00c).
Keep the Apple packaging and app outside this diff and leave `master`
as a clean mirror of upstream.

## Implementation

**Initialize unavailable GLES GPU timestamps to zero**

Native GLES can publish a nonzero sample count without a GPU timestamp
query. The getter then reads a result slot that was never populated. When
the allocator returns previously used memory, adjacent values can give a
plausible GPU duration even without a measurement.

Initialize the GPU result buffer once when constructing each frame. This
leaves CPU samples and the desktop GL query writes intact. A zero result
means the measurement is unavailable. No per-frame clearing is added.

On the arm64 iOS Simulator, initialize fresh query-sized allocations with
values one millisecond apart. Instantiate the utility with a GLES3 context,
expose each frame's result slots to the getter and inspect all 768 values.
The test allocator is linked only into the two test executables.

## Check the locked commits

Run `make review-gles` after preparing the framework and both source archives.
The local `upstream/master` ref must match the locked base. The review
checks the exact allocation change in the two archives and in Git. The
Simulator control replaces only the GLES utilities translation unit in the
packaged build. An upstream-only lock keeps the packaged check.

## Earlier 4.9 development measurements

The upstream control at `a7f39f70` retained all 768 injected values. The
[packaged build at `a34b5900`](https://github.com/casa-games/godot/commit/a34b590051552926cac00d93e03d76b5a5b2dba8)
returned zero for all 768 slots. A separate Simulator experiment saw a
false 1 ms in 222 of 240 controlled frames before the fix and zero after.
Normal allocations did not
reliably reproduce it. These observations apply to the earlier tests only.
They do not establish rendering speed or physical GPU behavior.

## Upstream review

Before any submission, refresh the base, recheck existing reports and the
[project instructions](https://github.com/godotengine/godot/blob/master/CONTRIBUTING.md),
and review authorship, AI disclosure, title and sign-off with the contributor.
The draft and test preparation used OpenAI Codex. No issue, PR or sign-off
is created by this check.
