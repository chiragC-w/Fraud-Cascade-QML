ifeq ($(OS),Windows_NT)
PYTHON ?= .venv/Scripts/python.exe
else
PYTHON ?= .venv/bin/python
endif

.PHONY: data baselines quantum cascade evaluate diagnostics report test serve demo all
.PHONY: setup start portal stop status doctor smoke integrity test-frontend test-portal test-all
data:
	$(PYTHON) -m src.data.prepare
quantum: data
	$(PYTHON) -m src.hybrid.qsvm
baselines: data
	$(PYTHON) -m src.baselines.train
cascade:
	$(PYTHON) -m src.hybrid.cascade
evaluate:
	$(PYTHON) -m src.evaluate.final
diagnostics:
	$(PYTHON) -m src.diagnostics.run
	$(PYTHON) -m src.diagnostics.scaling
report:
	$(PYTHON) -m src.evaluate.report
test:
	$(PYTHON) -m pytest tests -q
test-frontend:
	$(PYTHON) frontend/manage.py test
test-portal:
	$(PYTHON) -m django test app.portal.tests --settings=app.portal.settings
test-all: test test-frontend test-portal
# Install Ruff for lint and ci. Run security separately with Bandit and audit tools.
.PHONY: lint security ci
lint:
	$(PYTHON) -m ruff check --isolated --select E9,F63,F7,F82 .
	$(PYTHON) -m ruff check --isolated launcher/stack.py tests/test_portability.py
	$(PYTHON) -m ruff format --isolated --check launcher/stack.py tests/test_portability.py
security:
	$(PYTHON) -m bandit --ini .bandit -r . -ll
	$(PYTHON) launcher/dependencies.py audit
ci: test-all lint
setup:
ifeq ($(OS),Windows_NT)
	powershell.exe -NoProfile -File ./setup.ps1 -SetupOnly
else
	sh setup.sh --setup-only
endif
portal: start
start stop status doctor:
	$(PYTHON) run_desktop.py $@
smoke:
	$(PYTHON) -m launcher.smoke $(SMOKE_ARGS)
integrity:
	$(PYTHON) -m launcher.integrity --all $(BASELINE)
serve:
	$(PYTHON) -m uvicorn src.serve.api:app --host 127.0.0.1 --no-proxy-headers --port 8000
demo:
	$(PYTHON) -m streamlit run app/streamlit_demo.py
all: data
	$(PYTHON) -m src.hybrid.qsvm
	$(PYTHON) -m src.baselines.train
	$(PYTHON) -m src.hybrid.cascade
	$(PYTHON) -m src.evaluate.final
	$(PYTHON) -m src.diagnostics.run
	$(PYTHON) -m src.diagnostics.scaling
	$(PYTHON) -m src.evaluate.report
