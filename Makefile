export PATH := /opt/homebrew/bin:$(PATH)
PYTHON ?= python3.15
JOBS ?= 6
GODOT_BIN ?= /Applications/Godot.app/Contents/MacOS/Godot

.PHONY: doctor build verify verify-artifact package test test-abi probe-metal strict-editor verify-strict strict-path

build verify package doctor probe-metal:
	$(PYTHON) -EBs scripts/runtime.py $@ -j $(JOBS)

FRAMEWORK ?= build/libgodot.xcframework
verify-artifact:
	$(PYTHON) -EBs scripts/runtime.py $@ --framework "$(FRAMEWORK)"

test:
	$(PYTHON) -EBs -m unittest discover -s tests -v

test-abi:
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
