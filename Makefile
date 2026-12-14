PYTHON ?= python3
JOBS ?= 6
GODOT_BIN ?= /Applications/Godot.app/Contents/MacOS/Godot

.PHONY: build verify package test test-abi

build verify package:
	$(PYTHON) -EBs scripts/runtime.py $@ -j $(JOBS)

test:
	$(PYTHON) -EBs -m unittest discover -s tests -v

test-abi:
	$(PYTHON) -IB tests/abi/run.py "$(GODOT_BIN)"
