PY := .venv/bin/python
SOURCE ?= data/market_research
ARCHIVE ?= data/nexustrade
PRICES ?= $(ARCHIVE)/spy_options_prices_2021_2026/prices.csv
CHAIN ?= $(ARCHIVE)/spy_reduced_chain_2022_2026/chain.csv
CONTEXT ?= $(lastword $(sort $(wildcard data/research_context/*/)))
VIX ?= $(lastword $(sort $(wildcard data/research_indexes/*.csv)))
OUT ?= runs/demo
.PHONY: setup check test demo collect features train select validate experiment backtest shadow paper once dashboard status stop report backup halt

setup:
	python3.13 -m venv .venv
	$(PY) -m pip install -r requirements-dev.txt
	$(PY) -m pip check

check:
	$(PY) -m pip check
	$(PY) -m scripts.verify_environment
	.venv/bin/ruff check .
	.venv/bin/ruff format --check src/inference.py src/experiments.py src/shadow.py src/operations.py
	.venv/bin/mypy src/experiments.py

test:
	$(PY) -m unittest discover -s tests

demo:
	$(PY) -m src.train --demo --out "$(OUT)"

features:
	$(PY) -m src.pattern_research "$(PRICES)" "$(OUT)" --chart range_breakout

train:
	$(PY) -m src.operations train "$(PRICES)"

select:
	$(PY) -m src.operations select "$(ID)"

experiment:
	$(PY) -m src.candidates --prices "$(PRICES)" --chain "$(CHAIN)" --context "$(CONTEXT)" --vix "$(VIX)"

backtest:
	$(PY) -m src.paper_replay "$(BARS)" "$(OUT)"

validate:
	$(PY) -m unittest discover -s tests -p 'test_validation*.py'

ifeq ($(wildcard .agent_state/managed.json),)
collect:
	$(PY) -m src.market_monitor

shadow:
	$(PY) -m src.operations watch --source "$(SOURCE)"

paper once status stop report backup halt:
	$(PY) -m src.operations $@ --source "$(SOURCE)"

dashboard:
	$(PY) -m streamlit run dashboard.py --server.address localhost --server.port 8501 -- --run "$(OUT)"

else
# This checkout controls an isolated macOS deployment. All writes use its ledger.
status:
	$(PY) -m scripts.services status

paper:
	$(PY) -m scripts.services start shadow

dashboard:
	$(PY) -m scripts.services start dashboard

stop:
	$(PY) -m scripts.services stop shadow

report backup halt:
	$(PY) -m scripts.services $@

shadow once collect:
	@echo "Managed installation. Use make status. The paper worker includes shadow forecasting and launchd owns collection."
	@exit 1
endif
