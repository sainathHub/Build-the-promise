PY ?= .venv/bin/python

.PHONY: install up reseed test runlog
install:
	python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt
up:
	$(PY) run.py
reseed:
	$(PY) run.py --reseed
test:
	$(PY) -m pytest -q
runlog:
	$(PY) -m scripts.run_scenarios
