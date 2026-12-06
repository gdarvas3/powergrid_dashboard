.PHONY: install backfill ingest backtest forecast test frontend dev serve static install-service uninstall-service service-status

ROOT := $(abspath .)
UV := $(shell command -v uv)
PLIST := $(HOME)/Library/LaunchAgents/local.pgd.dashboard.plist
LOG := $(HOME)/Library/Logs/pgd-dashboard.log
DOMAIN := gui/$(shell id -u)

install:
	uv sync
	cd frontend && npm install

backfill:          ## load + weather since 2024, market data for the last 90 days
	uv run pgd ingest --backfill

ingest:            ## last 3 days + tomorrow
	uv run pgd ingest

backtest:
	uv run pgd backtest

forecast:
	uv run pgd forecast

test:
	uv run pytest -q

frontend:
	cd frontend && npm run build

dev:               ## API on :8000, Vite dev server on :5173 (proxies /api)
	PGD_AUTO_REFRESH=0 uv run pgd serve --reload & cd frontend && npm run dev

serve: frontend    ## build the frontend and serve everything on :8000
	uv run pgd serve

static:            ## backend-free site in frontend/dist-static, as deployed to GitHub Pages
	cd frontend && VITE_STATIC_DATA=1 npm run build
	uv run pgd export-static

# macOS: run the dashboard as a login service on http://127.0.0.1:8000 (restarts if it dies).
install-service: frontend
	mkdir -p $(HOME)/Library/LaunchAgents $(HOME)/Library/Logs
	sed -e 's|__ROOT__|$(ROOT)|g' -e 's|__UV__|$(UV)|g' -e 's|__LOG__|$(LOG)|g' deploy/launchd/pgd.plist.template > $(PLIST)
	-launchctl bootout $(DOMAIN) $(PLIST) 2>/dev/null
	launchctl bootstrap $(DOMAIN) $(PLIST)
	@echo "Installed. Logs: $(LOG)"

uninstall-service:
	-launchctl bootout $(DOMAIN) $(PLIST)
	rm -f $(PLIST)

service-status:
	@launchctl print $(DOMAIN)/local.pgd.dashboard | grep -E "state|pid|last exit" || true
	@curl -s -o /dev/null -w "http://127.0.0.1:8000 -> HTTP %{http_code}\n" http://127.0.0.1:8000/api/zones || true
