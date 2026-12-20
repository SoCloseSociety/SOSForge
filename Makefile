# API port: `make dev-api smoke stop-api PORT=8320` lets parallel work share the
# machine without stepping on the main dev server.
PORT ?= 8300

# EVERY target is listed here, and that is not cosmetic: a target missing from
# .PHONY is shadowed by any file or directory of the same name at the repo
# root. `audit` was the dangerous one -- the live-data audit whose failure mode
# is saying nothing, so `make audit` silently doing nothing would look exactly
# like a clean audit. Add a target, add it here.
.PHONY: help install dev dev-api dev-web test test-backend test-frontend test-tools ci \
	lint fmt typecheck check-env alert-rules check-alert-rules build up down logs \
	smoke audit responsive stop-api restart-api clean \
	drill drill-list drill-serve bench bench-core bench-geocode ws-load location-e2e \
	agent-setup agent-test agent-check agent-run agent-install publish-apk

VENV := backend/.venv
PY := $(VENV)/bin/python

# Digits are in the grep class on purpose: without them `location-e2e` is a
# documented target that `make help` never mentions.
help:
	@grep -E '^[a-zA-Z0-9-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS=":.*?## "}; {printf "  \033[36m%-17s\033[0m %s\n", $$1, $$2}'

# Two things this does NOT install, both deliberate and both documented where
# they bite: `npm install` resolves fresh versions while CI and the Dockerfile
# use `npm ci` from the lockfile (so the versions you test are not always the
# versions that ship), and Playwright is absent from the `dev` extra, so
# `make location-e2e` needs one more pip install. See `make test`.
install: ## create the backend venv and install the frontend
	cd backend && uv venv --python 3.12 .venv
	cd backend && uv pip install --python .venv/bin/python -e ".[dev]"
	cd frontend && npm install

dev: ## run API + frontend (two terminals: dev-api / dev-web)
	@echo "make dev-api  puis  make dev-web"

dev-api: ## FastAPI with auto-reload on :$(PORT) (default 8300)
	cd backend && .venv/bin/python -m uvicorn app.main:app --reload --host 127.0.0.1 --port $(PORT)

# NEVER stop this API by process pattern. Every SuiteForge product runs
# "uvicorn app.main:app": a `pkill -f "uvicorn app.main:app"` also kills
# ScanGithub (:8894) and the others, and that mistake has already cost another
# session its in-flight sweeps. The port, on the other hand, is ours alone.
# -sTCP:LISTEN is mandatory: without it, `lsof -ti tcp:8300` ALSO returns the
# CLIENT sockets connected to that port (a browser tab, dev-web's Vite proxy,
# Sentinel...), and the kill hit those clients instead of the server.
# Measured 2026-10-01 on :8888 -- the only result was Sentinel (outbound).
stop-api: ## stop ONLY the SOSForge API, by its port
	@lsof -ti tcp:$(PORT) -sTCP:LISTEN | xargs kill 2>/dev/null || echo "no SOSForge API on :$(PORT)"

restart-api: stop-api ## restart the SOSForge API cleanly
	@sleep 1
	cd backend && SOS_DATA_DIR=./data .venv/bin/python -m uvicorn app.main:app \
		--host 127.0.0.1 --port $(PORT)

dev-web: ## Vite frontend on :5380 (proxies /api and /ws to :8300)
	cd frontend && npm run dev

# `make test` is the fast loop. It is deliberately NOT the whole gate, and the
# gap used to be undocumented: CI (.github/workflows/ci.yml) runs strictly more
# than this. What `make test` does NOT cover:
#
#   * the agent's own test suite       -> `cd agent && pytest tests -q`, or `make ci`
#   * `ruff format --check`            -> `make fmt` rewrites, CI only checks
#   * `mypy app` and `tsc --noEmit`    -> `make typecheck`
#   * `npm run build`                  -> `make build`
#   * `.env.example` completeness      -> `make check-env`
#   * the vendored alert-rules copies  -> `make check-alert-rules`
#   * tools/test_audit_live.py         -> `make test-tools`
#   * `npm ci` vs `npm install`        -> CI installs from the LOCKFILE, this
#     Makefile resolves fresh versions, so a green `make test` can pass on
#     dependency versions the Docker image (which uses `npm ci`) never builds.
#
# `make ci` runs the whole gate the way CI does. Run that before saying done.
test: ## backend + frontend tests (the fast loop -- see `make ci` for the full gate)
	cd backend && .venv/bin/python -m pytest tests -q
	cd frontend && npx vitest run

test-backend: ## normalizer tests on real payloads
	cd backend && .venv/bin/python -m pytest tests -q

test-frontend: ## store, filters, i18n and rendering tests
	cd frontend && npx vitest run

# tools/test_audit_live.py pins the defect detectors of tools/audit_live.py.
# backend/pyproject.toml sets testpaths = ["tests"], so a `pytest` run from
# backend/ never reaches it: those 7 tests were run by NOTHING until round 3.
# A check that silently stops firing is worse than no check, so it is named
# here and in CI, explicitly, by path.
test-tools: ## the tools' own tests (audit_live defect detectors + drill guards)
	$(PY) -m pytest tools/test_audit_live.py -q
	cd backend && .venv/bin/python -m pytest tests/test_drill_guards.py -q

ci: ## everything CI runs, in CI's order -- a green here is a green there
# The drill is LAST because it is the slowest, but it is not optional: it is the
# only check that can see the four alerting surfaces disagree with each other.
# It was missing from this target until 2026-12-20 while .github/workflows/ci.yml
# ran it, so `make ci` was green on a tree where the desktop agent and the web
# ignored a rule the vendored table declared and Android obeyed -- which is
# exactly the divergence the drill exists to catch, and it shipped.
	cd backend && .venv/bin/ruff check app tests
	cd backend && .venv/bin/ruff format --check app tests
	cd backend && .venv/bin/python -m mypy app
	cd backend && .venv/bin/python -m pytest tests -q
	$(MAKE) check-env
	$(MAKE) check-alert-rules
	$(MAKE) test-tools
	cd agent && PYTHONPATH=. $(CURDIR)/$(PY) -m pytest tests -q
	cd frontend && npx tsc --noEmit
	cd frontend && npx vitest run
	cd frontend && npm run build
	$(MAKE) drill

check-env: ## fail if the code reads a setting .env.example does not document
	@$(PY) tools/check_env_example.py

alert-rules: ## regenerate alert-rules.json from backend/app/alert_rules.py, everywhere
	@$(PY) tools/check_alert_rules.py --write

check-alert-rules: ## fail if a vendored alert-rules.json is stale
	@$(PY) tools/check_alert_rules.py

lint: ## ruff
	cd backend && .venv/bin/ruff check app tests

fmt: ## ruff formatting
	cd backend && .venv/bin/ruff format app tests

typecheck: ## types: TypeScript AND Python
	cd frontend && npx tsc --noEmit
	cd backend && .venv/bin/python -m mypy app

build: ## production build of the frontend
	cd frontend && npm run build

up: ## full docker stack on http://localhost:8380
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f --tail=100

responsive: ## measure the layout in a real browser at every breakpoint (needs make dev-web)
	@backend/.venv/bin/python tools/responsive.py

# ----------------------------------------------------------- drills + benches
# tools/drill.py is the ONLY end-to-end notification harness: it starts the
# real app in-process on loopback with the real sources off and a fresh temp
# data dir, replays tools/drills/*.json through the real normalizers, and
# asserts the exact messages every client shape receives. `check` exits 1 on
# any divergence, which is what makes it usable as a gate.
# Its containment is pinned by backend/tests/test_drill_guards.py (loopback
# only, its own temp dir only, `[DRILL]` in every event). Never relax those to
# make a drill run somewhere else.

drill: ## end-to-end notification drill: replay the 8 scenarios and assert every client
	@$(PY) tools/drill.py check $(ARGS)

drill-list: ## the drill scenarios, the homes and the client URLs
	@$(PY) tools/drill.py list

drill-serve: ## play the scenarios and keep serving, for a real client to attach
	@$(PY) tools/drill.py serve $(ARGS)

bench: bench-core bench-geocode ## both micro-benchmarks

bench-core: ## dedupe / ring / pipeline throughput
	@$(PY) tools/bench_core.py $(ARGS)

bench-geocode: ## reverse-geocoding cost per event
	@$(PY) tools/bench_geocode.py $(ARGS)

ws-load: ## hold N websockets open against a running API and measure the fan-out
	@$(PY) tools/ws_load.py $(ARGS)

# Playwright is NOT installed by `make install` (it is not in
# backend/pyproject.toml's `dev` extra, which this lane does not own). The tool
# now says so itself and exits 2 instead of throwing ModuleNotFoundError.
location-e2e: ## "use my location" in a real Chrome (needs: pip install playwright)
	@$(PY) tools/location_e2e.py $(ARGS)

smoke: ## check the API is up and the sources respond
	@curl -sf http://127.0.0.1:$(PORT)/healthz | python3 -m json.tool
	@curl -sf http://127.0.0.1:$(PORT)/api/sources | python3 -c "import json,sys;[print(f\"{s['name']:9} up={s['connected']} vus={s['events_seen']}\") for s in json.load(sys.stdin)['sources']]"

audit: ## live DATA audit, production vs the API on :$(PORT) (ARGS="--save DIR --json FILE")
	@$(PY) tools/audit_live.py --target prod=https://sosforge.soclose.co \
		--target local=http://127.0.0.1:$(PORT) --ui local=frontend $(ARGS)

clean:
	rm -rf backend/data backend/.venv frontend/node_modules frontend/dist

# Every field of downloads/latest.json is read back from the APK (aapt2,
# apksigner, its bytes); nothing about a release is typed here but its notes.
# Needs the Android SDK build-tools, so it runs on the Mac; downloads/README.md
# says how the result reaches the server. It also refuses anything below, or
# beside, what https://sosforge.soclose.co already serves: downloads/ is
# gitignored, so this clone's copy is not the reference.
publish-apk: ## put a signed APK up for download -- make publish-apk APK=path [NOTES_EN=".."] [NOTES_FR=".."]
	@test -n "$(APK)" || { echo "usage: make publish-apk APK=path/to/sosforge.apk"; exit 2; }
	python3 tools/publish_apk.py "$(APK)" --notes-en "$(NOTES_EN)" --notes-fr "$(NOTES_FR)"

# ---------------------------------------------------------------- local agent

agent-setup: ## configure the local agent -- make agent-setup CITY="Sendai"
	cd agent && PYTHONPATH=. $(CURDIR)/$(PY) -m sosforge_agent setup $(if $(CITY),--city "$(CITY)") $(ARGS)

agent-test: ## send one test notification (also triggers the macOS permission prompt)
	cd agent && PYTHONPATH=. $(CURDIR)/$(PY) -m sosforge_agent test

agent-check: ## replay the last 24 h and show what the agent WOULD have said
	cd agent && PYTHONPATH=. $(CURDIR)/$(PY) -m sosforge_agent check

agent-run: ## run the agent in the foreground
	cd agent && PYTHONPATH=. $(CURDIR)/$(PY) -m sosforge_agent run

agent-install: ## install it as a background service that starts at login (macOS)
	cd agent && ./install-macos.sh
