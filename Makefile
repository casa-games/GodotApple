PYTHON ?= python3
JOBS ?= 6

.PHONY: build verify package test

build verify package:
	$(PYTHON) -EBs scripts/runtime.py $@ -j $(JOBS)

test:
	$(PYTHON) -EBs -m unittest discover -s tests -v
