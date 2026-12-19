export PATH := /opt/homebrew/bin:$(PATH)
PYTHON ?= python3.15
JOBS ?= 6
.DEFAULT_GOAL := build
GODOT_BIN ?= $(shell $(PYTHON) -IB scripts/editor.py path)

.PHONY: editor editor-check rebuild
editor:
	$(PYTHON) -IB scripts/editor.py setup -j $(JOBS)

editor-check:
	$(PYTHON) -IB scripts/editor.py verify

.PHONY: doctor build verify verify-artifact package test test-abi probe-metal strict-editor verify-strict strict-path

build rebuild verify package doctor probe-metal:
	$(PYTHON) -EBs scripts/runtime.py $@ -j $(JOBS)

FRAMEWORK ?= build/libgodot.xcframework
verify-artifact:
	$(PYTHON) -EBs scripts/runtime.py $@ --framework "$(FRAMEWORK)"

test:
	$(PYTHON) -EBs -m unittest discover -s tests -v

test-abi: editor-check
	$(PYTHON) -IB tests/abi/run.py "$(GODOT_BIN)"

strict-editor verify-strict strict-path:
	$(PYTHON) -IB tests/strict_editor.py $@ -j $(JOBS)

.PHONY: probe-simulator-metal
probe-simulator-metal:
	$(PYTHON) -IB tests/simulator_metal.py -j $(JOBS)

.PHONY: test-fork test-gles
test-fork:
	$(PYTHON) -IB tests/fork_delta.py

test-gles: test-fork
	$(PYTHON) -IB tests/gles_timestamps.py

.PHONY: probe-simulator-gpu
probe-simulator-gpu:
	$(PYTHON) -IB tests/simulator_gpu.py

# Explicit recovery when Homebrew has advanced past the signed-off toolchain.
# UV from the environment or command line remains authoritative.
UV_PIN := $(shell /usr/bin/plutil -extract uv raw config/apple.json)
ifneq ($(wildcard build/tools/uv-$(UV_PIN)),)
export UV ?= $(CURDIR)/build/tools/uv-$(UV_PIN)
endif

.PHONY: restore-uv review-gles
restore-uv:
	$(PYTHON) -IB tools/restore_uv.py

GODOT_SOURCE ?= ../godot
review-gles: test-gles
	$(PYTHON) -IB tests/review_gles.py "$(GODOT_SOURCE)"
