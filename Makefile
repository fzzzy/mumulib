.PHONY: check lint fix typecheck test py-test browser-test node-test build dist \
	python-sync \
	node_modules browsers run stop tail dev server server-exists declarations clean tags \
	pages production certs

# The fixtures' dev server. ts/vite.config.mts has the same default, 5750.
PORT := 5750
# The dev server for the pages Python serves, ts/pages. It's always on this
# port, and only on this machine. Python proxies /mumulib-vite/ to it.
PAGES_PORT := 5757
LOG := $(CURDIR)/var/log

# make run and make server run one of the examples in py/fixtures.

# Set SERVER=<name> to run one other than hello.
SERVER ?= hello
SERVER_PORT ?= 5758
# HTTPS, if there's a certificate. Browsers only use HTTP/2 over HTTPS, and
# HTTP/2 carries every request and stream of every tab on one connection.
# Over HTTP/1.1 a browser opens at most six connections to a server, and
# each page with a change stream open uses one up for good.
SERVER_HTTPS_PORT ?= 5759
CERT := var/certs/dev.pem
CERT_KEY := var/certs/dev-key.pem
# Where the server listens: plain HTTP, and HTTPS if there's a certificate.
# With a certificate, --bind is HTTPS and --insecure-bind is plain HTTP.
# Without one, plain HTTP is --bind, because given only --insecure-bind,
# Hypercorn also binds its own default, 127.0.0.1:8000.
BINDS = $(if $(wildcard $(CERT)),--insecure-bind 127.0.0.1:$(SERVER_PORT) \
	--bind 127.0.0.1:$(SERVER_HTTPS_PORT) --certfile $(CERT) --keyfile $(CERT_KEY),\
	--bind 127.0.0.1:$(SERVER_PORT))

# The TypeScript library is in ts/ and the Python one in py/.

# Every Python tool runs through uv from py/, and every npm script runs in
# ts/.
# Flags for every uv command: the dev extra, from the lock file unchanged.
UV_FLAGS := --extra dev --locked
UV := uv run --directory py $(UV_FLAGS)
# A Python example's server is the exception. It runs from the root, so its
# data, var/data, is next to var/log, but it still uses py/'s project and
# imports from py/. It runs Hypercorn, for HTTP/2, through mumulib.serve.
# mumulib itself doesn't need any particular ASGI server.
SERVE := uv run --project py $(UV_FLAGS) env PYTHONPATH=py python -m mumulib.serve
# Restart the server when py/ changes, using watchfiles. Its SIGINT reaches
# the app, which runs as one process with --workers 0, and the app ends its
# event streams on SIGINT, so the server stops right away even with pages
# open. Hypercorn's own --reload doesn't signal the app, and waits for the
# streams for as long as a tab is open.
RELOADING = uv run --project py $(UV_FLAGS) env PYTHONPATH=py \
	watchfiles --filter python --sigint-timeout 5 \
	"python -m mumulib.serve fixtures.$(SERVER):app --workers 0 $(BINDS) --graceful-timeout 1" py
# Serve the example's pages from Vite's dev server, not from their build.
DEVELOPMENT := MUMULIB_DEVELOPMENT=1
NPM := cd ts && npm


check: lint typecheck build test


lint: node_modules python-sync
	$(NPM) run lint
	$(UV) ruff check
	$(UV) ruff format --check

fix: node_modules python-sync
	$(NPM) run format
	$(UV) ruff check --fix
	$(UV) ruff format

typecheck: node_modules python-sync
	$(NPM) run typecheck
	cd ts && node src/vite/sfc-check.mjs --project tsconfig.fixtures.json --declarations fixtures pages
	$(UV) pyright


test: py-test browser-test node-test

py-test: python-sync
	$(UV) pytest --cov=mumulib --cov-branch

# Run the browser tests against Vite's instrumented dev server, then report
# ts/src/'s coverage with nyc.
browser-test: node_modules browsers
	$(NPM) run test:browser
	$(NPM) run coverage

# Pack the package as it would be published, install it, and use it from
# Node, with domino's DOM.
node-test: dist
	cd ts && node scripts/node-check.mjs


build: python-sync dist pages

# Build the npm package in ts/dist. Copy its browser build into the Python
# package, which serves it at /mumulib/browser/ and ships it in the wheel.
# The entry, index.mjs, is renamed mumulib.mjs, because a file named index
# is served at its directory's slash, not under its own name. No module
# imports it. Also copy the whole npm package into the Python package.
dist: node_modules ts/README.md py/README.md
	$(NPM) run build
	rm -rf py/mumulib/browser
	cp -R ts/dist/browser/src py/mumulib/browser
	mv py/mumulib/browser/index.mjs py/mumulib/browser/mumulib.mjs
	rm -rf py/mumulib/npm
	mkdir py/mumulib/npm
	cp -R ts/package.json ts/LICENSE ts/dist py/mumulib/npm/

# The README, copied into each package for npm's and PyPI's pages. The
# Python package names it as its readme, so it is there before uv builds it.
ts/README.md py/README.md: README.md
	cp README.md $@

python-sync: py/README.md
	uv sync --project py $(UV_FLAGS)

node_modules: ts/node_modules

# Install the browsers the installed Playwright drives, chromium and webkit,
# as ts/playwright.config.ts names them. A version bump needs new builds,
# and install only fetches the ones that are missing.
browsers: node_modules
	cd ts && npx playwright install chromium webkit

ts/node_modules: ts/package.json ts/package-lock.json
	$(NPM) ci
	touch ts/node_modules


# Run the fixtures in the background:
# - The TypeScript fixtures, from Vite at http://127.0.0.1:$(PORT)/.
# - A Python example (SERVER=<name>), from Hypercorn in development at
#   http://127.0.0.1:$(SERVER_PORT)/, and on https at $(SERVER_HTTPS_PORT) if
#   there's a certificate (see make certs).
# - The example's pages, from their own Vite on $(PAGES_PORT), through the
#   Python server.
# Each reloads when its code changes, and logs to var/log. A service is
# whatever holds its port: run frees the ports first, stop signals whatever
# holds them, and neither needs a pidfile.
run: node_modules python-sync server-exists declarations
	@mkdir -p "$(LOG)"
	@$(MAKE) --no-print-directory stop > /dev/null
	@cd ts && exec npx vite > "$(LOG)/vite.log" 2>&1 < /dev/null &
	@cd ts && exec npx vite --config vite.pages.config.mts \
		> "$(LOG)/vite-pages.log" 2>&1 < /dev/null &
	@PYTHONUNBUFFERED=1 $(DEVELOPMENT) exec $(RELOADING) \
		> "$(LOG)/server.log" 2>&1 < /dev/null &
	@$(call wait_for_port,$(PORT),vite)
	@$(call wait_for_port,$(PAGES_PORT),vite-pages)
	@$(call wait_for_port,$(SERVER_PORT),server)
	@echo "Fixtures: http://127.0.0.1:$(PORT)/"
	@echo "Python:   http://127.0.0.1:$(SERVER_PORT)/  (fixtures/$(SERVER).py)"
	@$(if $(wildcard $(CERT)),echo "HTTP/2:   https://localhost:$(SERVER_HTTPS_PORT)/",echo "HTTP/2:   none: make certs, for https://localhost:$(SERVER_HTTPS_PORT)/")
	@echo "Pages:    http://127.0.0.1:$(PAGES_PORT)/mumulib-vite/  (ts/pages, for Python)"
	@echo "Logs:     make tail"
	@echo "Stop:     make stop"

stop:
	@$(call stop_port,$(PORT),Vite)
	@$(call stop_port,$(PAGES_PORT),The pages' Vite)
	@$(call stop_port,$(SERVER_PORT),The Python server)
	@$(call stop_port,$(SERVER_HTTPS_PORT),The Python server's HTTPS)

# -F rather than -f, so a log that run truncates is followed from its new
# start.
tail:
	@tail -F "$(LOG)/vite.log" "$(LOG)/vite-pages.log" "$(LOG)/server.log"

dev: run tail

# Wait up to ten seconds for something to listen on port $(1). If nothing
# does, show the end of var/log/$(2).log and fail.
define wait_for_port
for i in $$(seq 20); do \
	lsof -ti tcp:$(1) -sTCP:LISTEN > /dev/null && exit 0; sleep 0.5; \
done; \
echo "Nothing is listening on port $(1); the end of $(LOG)/$(2).log:" >&2; \
tail -20 "$(LOG)/$(2).log" >&2; exit 1
endef

# The processes holding port $(1): listening on it, or bound to it without
# listening. uvicorn's reloader does the latter while its app fails to
# import, which a LISTEN-only search misses, even though nothing else can
# bind the port. A connection to or from the port belongs to someone else,
# such as a browser. Also include the watchfiles process a holder runs
# under, which would restart it on the next change. Stopping the server
# means stopping that too.
port_holders = lsof -nP -iTCP:$(1) -sTCP:LISTEN,CLOSED -Fpn \
	| awk '/^p/ { pid = substr($$0, 2) } /^n/ && !/->/ { print pid }' | sort -u \
	| while read pid; do echo $$pid; parent=$$(ps -o ppid= -p $$pid | tr -d ' '); \
		ps -o command= -p $$parent 2> /dev/null | grep -q watchfiles && echo $$parent; done \
	| sort -u

# Succeed if any of the processes $(1) is still running. It runs in a
# subshell, so its exit doesn't exit the caller. kill -0 with all of them at
# once fails as soon as one is gone, which would report too early that all
# of them are.
any_alive = ( for pid in $(1); do kill -0 $$pid 2> /dev/null && exit 0; done; exit 1 )

# Send SIGTERM to every process holding port $(1), such as both uvicorn's
# reloader and its worker. Then wait for those processes to exit, not just
# for the port to be free: a server waiting on open connections has closed
# its listening socket but is still running. If any are left after five
# seconds, send SIGKILL, and say so.
define stop_port
pids=$$($(call port_holders,$(1))); \
if [ -z "$$pids" ]; then echo "$(2) was not running (port $(1))."; exit 0; fi; \
kill $$pids 2> /dev/null; \
for i in $$(seq 50); do \
	$(call any_alive,$$pids) || { echo "$(2) stopped (port $(1))."; exit 0; }; \
	sleep 0.1; \
done; \
echo "$(2) was still running five seconds after SIGTERM; sending SIGKILL." >&2; \
kill -9 $$pids 2> /dev/null; \
sleep 0.5; \
if $(call any_alive,$$pids) || [ -n "$$($(call port_holders,$(1)))" ]; then \
	echo "Port $(1) is still held." >&2; exit 1; \
fi; \
echo "$(2) stopped (port $(1))."
endef


# Write <name>.sfc.html.d.ts for each example and page component, so tsc and
# editors know its class. They're written even if a component has a type
# error, which make check reports.
declarations: node_modules
	-@cd ts && node src/vite/sfc-check.mjs --declarations fixtures pages > /dev/null

# Run a Python example in the foreground, reloading when its code changes.
# Its pages come from their Vite dev server, which make run starts.
server: python-sync server-exists
	$(DEVELOPMENT) $(RELOADING)

# Bundle and code-split the pages Python serves into ts/build/pages.
pages: node_modules
	cd ts && npx vite build --config vite.pages.config.mts

# Run a Python example in production, in the foreground. Its pages are
# built and served by Python under /mumulib-vite/, with no Vite running.
production: python-sync server-exists dist pages
	$(SERVE) fixtures.$(SERVER):app $(BINDS)

# Make the certificate for HTTPS with mkcert, for the names this machine is
# reached by. A machine trusts mkcert's root once `mkcert -install` has run
# there.
certs:
	@command -v mkcert > /dev/null || { echo "No mkcert: brew install mkcert, then mkcert -install"; exit 1; }
	@mkdir -p var/certs
	mkcert -cert-file $(CERT) -key-file $(CERT_KEY) localhost 127.0.0.1 ::1

server-exists:
	@test -f py/fixtures/$(SERVER).py || { \
		echo "No py/fixtures/$(SERVER).py; there are:" \
			$$(cd py/fixtures && ls *.py | grep -v -e _test -e __init__ | sed 's/\.py$$//') >&2; \
		exit 1; }


# Remove everything generated rather than written: dependencies, builds,
# the tools' caches, generated declarations, test results, and Finder's
# .DS_Store files.
clean:
	rm -rf var ts/node_modules ts/dist ts/build ts/.nyc_output ts/coverage-frontend \
		ts/test-results ts/playwright-report ts/README.md py/README.md \
		py/.venv py/.coverage py/.pytest_cache py/mumulib.egg-info py/mumulib/browser \
		.ruff_cache py/.ruff_cache
	find py -name __pycache__ -prune -exec rm -rf {} +
	find ts/fixtures ts/pages -name '*.sfc.html.d.ts' -delete
	find . -name .DS_Store -not -path './.git/*' -delete


tags: python-sync
	$(UV) python mumulib/tags.py
