# GLES timestamps · local review

The 4.8 runtime already includes [beba575](https://github.com/casa-games/godot/commit/beba57516cbe014677904d49ec1de45a4eb38ab5).
For engine review use only the one-file [master port](https://github.com/casa-games/godot/commit/a34b590051552926cac00d93e03d76b5a5b2dba8).
It credits the [original GodotApple patch](https://github.com/casa-games/GodotApple/commit/d7a8e68446eb112ad3df35feed7b513e59c0d00c).
The Apple packaging and app do not belong in the engine diff.

## Candidate description for review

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
The control retained all 768 injected values. With the fix all 768 were zero.
The test allocator is linked only into the two test executables.

## Evidence and limits

Run `make review-gles` after preparing the framework and both source archives.
The check refuses unrelated or mismatched diffs, or a changed local master
tip. The 4.8 control and packaged build share the same framework aside from
the control translation unit. The checked master at `a7f39f70` has identical
before and after utility sources. This is a source comparison on master.
The prior independent 4.9 Simulator experiment saw a false 1 ms in 222 of
240 controlled frames before and zero after. Normal allocations did not
reliably reproduce it. No claim about speed or physical GPUs follows.

Before any submission, refresh the base, recheck existing reports and the
[project instructions](https://github.com/godotengine/godot/blob/master/CONTRIBUTING.md),
and review authorship, AI disclosure, title and sign-off with the contributor.
The draft and test preparation used OpenAI Codex. No issue, PR or sign-off
is created by this check.
