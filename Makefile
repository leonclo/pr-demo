# Unix/Git-Bash-with-make entry points. Windows equivalents live in tasks/*.cmd.
ifeq ($(OS),Windows_NT)
PY := .venv/Scripts/python.exe
else
PY := .venv/bin/python
endif

.PHONY: setup web up down data dev check test lint

setup:
	python -m venv .venv
	$(PY) -m pip install -r requirements.txt
	$(MAKE) web

web:
	cd web && npm ci && npm run build

up:
	docker compose up -d --wait

down:
	docker compose down

# migrate, then load and index the firm's data if its files changed
data: up
	$(PY) -m app.cli setup

dev: data
	test -f app/static/index.html || $(MAKE) web
	$(PY) -m uvicorn app.main:app --reload --port 8000

# is the firm's folder (FIRM_DIR) valid?
check:
	$(PY) -m app.cli check

test: up
	$(PY) -m pytest -q

lint:
	$(PY) -m ruff check app tests firms
