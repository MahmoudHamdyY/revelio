.DEFAULT_GOAL := help

UV ?= uv
PYTHON ?= 3.14.6
SCAN_DIRS ?=
AGENTS ?=
PORT ?= 7383
HOST ?= 127.0.0.1
EDITABLE ?= 0
DRY_RUN ?= 0
ALL_AGENTS ?= 0

INSTALL_FLAGS :=
ifeq ($(DRY_RUN),1)
	INSTALL_FLAGS += --dry-run
endif
ifeq ($(ALL_AGENTS),1)
	INSTALL_FLAGS += --all-agents
endif

SCAN_FLAGS := $(foreach dir,$(SCAN_DIRS),--scan "$(dir)")
AGENT_FLAGS := $(foreach a,$(AGENTS),--agent "$(a)")

.PHONY: help install install-cli install-skills uninstall-skills uninstall dev test lint format browse reindex validate status clean

help: ## Show available Make targets
	@echo ""
	@echo "  revelio — Local OKF Knowledge Graph & Agent Memory CLI"
	@echo ""
	@grep -E '^[a-zA-Z0-9_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'
	@echo ""
	@echo "  Variables:"
	@echo "    AGENTS=\"\"                       Optional agent filter: factory, claude, gemini, codex (default: auto-detect)"
	@echo "    SCAN_DIRS=\"\"                    Optional dirs to scan for project AGENTS.md files (default: global-only)"
	@echo "    DRY_RUN=1                       Preview skill/AGENTS.md changes without writing"
	@echo "    ALL_AGENTS=1                    Install skills/rules for all supported agents (Factory Droid, Claude Code, Gemini, Codex)"
	@echo "    EDITABLE=1                      Install CLI in editable mode"
	@echo "    PORT=7383                       Port for 'make browse'"
	@echo ""

install: install-cli init-home install-skills ## Install CLI globally, initialize ~/.revelio, and inject agent skills/AGENTS.md
	@echo ""
	@echo "  Revelio installed! Run 'revelio help' or 'revelio browse' to get started."

install-cli: ## Install the 'revelio' CLI binary globally via uv
ifeq ($(EDITABLE),1)
	$(UV) tool install --python $(PYTHON) --force --editable .
else
	$(UV) tool install --python $(PYTHON) --force .
endif

init-home: ## Initialize ~/.revelio OKF bundle and local SQLite index
	revelio init

install-skills: ## Install Revelio SKILL.md and inject instructions into global & scanned AGENTS.md files
	revelio install $(AGENT_FLAGS) $(SCAN_FLAGS) $(INSTALL_FLAGS)

uninstall-skills: ## Cleanly remove Revelio skill files and AGENTS.md marker blocks
	revelio install --uninstall $(INSTALL_FLAGS)

uninstall: uninstall-skills ## Remove installed agent skills/blocks and uninstall the global CLI
	-$(UV) tool uninstall revelio

dev: ## Create/update local dev virtual environment with test & lint tools
	$(UV) sync --all-extras

test: ## Run the automated test suite (fast offline mode)
	REVELIO_EMBEDDER=hash $(UV) run pytest -v

test-all: ## Run all tests including real ONNX embedding integration test
	$(UV) run pytest -v

lint: ## Run ruff linter
	$(UV) run ruff check src tests

format: ## Format code with ruff
	$(UV) run ruff format src tests

browse: ## Launch the localhost Revelio web graph & search explorer
	revelio browse --host $(HOST) --port $(PORT)

reindex: ## Rebuild the SQLite vector/FTS5/graph index from ~/.revelio/okf
	revelio reindex

validate: ## Validate OKF v0.3 conformance across ~/.revelio/okf
	revelio validate

status: ## Show OKF bundle stats, index health, and managed agent targets
	revelio status

clean: ## Remove build artifacts and local caches
	rm -rf dist build *.egg-info src/*.egg-info .pytest_cache .ruff_cache
	find src tests -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
