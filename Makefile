ifeq ($(OS),Windows_NT)
PYTHON ?= py -3.12
else
PYTHON ?= python3.12
endif

.PHONY: run test benchmark stress serve lint verify
run test benchmark stress serve lint verify:
	$(PYTHON) scripts/bootstrap.py $@
