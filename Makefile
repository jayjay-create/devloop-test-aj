.PHONY: check

check:
	@plan=$$(tr -d '\r' < docs/agents/checks.md | awk -F'|' 'NF >= 8 { if (!seen++) next; for (i = 2; i <= 8; i++) gsub(/^[ \t`]+|[ \t`]+$$/, "", $$i); if ($$2 ~ /^[-:]+$$/) next; if ($$8 !~ /^(filled$$|skipped \((state|user)\):)/) print "empty", $$2; else if ($$7 == "yes" && $$8 == "filled" && $$4 != "-" && $$4 != "") print "run", $$4; else print "off", $$2 }'); \
	if [ -z "$$plan" ]; then echo "check: docs/agents/checks.md holds no row of the check table"; exit 1; fi; \
	undecided=$$(printf '%s\n' "$$plan" | awk '$$1 == "empty" { printf "%s ", $$2 }'); \
	if [ -n "$$undecided" ]; then \
	  files=$$(git ls-files --cached --others --exclude-standard) || files=unreadable; \
	  if printf '%s\n' "$$files" | grep -v -E '\.md$$|^LICENSE[^/]*$$|^\.gitignore$$|^\.gitattributes$$|^\.editorconfig$$|^\.claude/|^\.github/workflows/checks\.yml$$|^(GNUm|[Mm])akefile$$' | grep -q .; then \
	    echo "check: this project holds code, and these check classes are not decided yet: $$undecided"; \
	    echo "check: run /devloop:setup-checks on this branch, which decides them"; \
	    exit 1; \
	  fi; \
	  echo "check: nothing to check yet, this project holds no code"; \
	  exit 0; \
	fi; \
	red=; \
	for target in $$(printf '%s\n' "$$plan" | awk '$$1 == "run" { print $$2 }'); do \
	  $(MAKE) "$$target" || red="$$red $$target"; \
	done; \
	if [ -n "$$red" ]; then echo "check: red:$$red"; exit 1; fi

PY = haushalt tests
PAGE = haushalt/page
BIOME = npx --no-install biome

.PHONY: fmt fmt-file fmt-write lint lint-file types

fmt:
	uv run ruff format --check $(PY)
	$(BIOME) format $(PAGE)

fmt-file:
	@test -n "$(FILE)" || { echo "fmt-file: FILE=<path> is missing"; exit 1; }
	@case "$(FILE)" in *.py) uv run ruff format --check "$(FILE)";; *) $(BIOME) format "$(FILE)";; esac

fmt-write:
	uv run ruff format $(PY)
	$(BIOME) format --write $(PAGE)

lint:
	uv run ruff check $(PY)
	$(BIOME) lint --error-on-warnings $(PAGE)

lint-file:
	@test -n "$(FILE)" || { echo "lint-file: FILE=<path> is missing"; exit 1; }
	@case "$(FILE)" in *.py) uv run ruff check "$(FILE)";; *) $(BIOME) lint --error-on-warnings "$(FILE)";; esac

types:
	uv run mypy

.PHONY: test-file test-one test-unit test-integration test-e2e

test-unit:
	uv run pytest -q tests --ignore=tests/test_web.py --ignore=tests/test_page.py

test-file:
	@test -n "$(FILE)" || { echo "test-file: FILE=<path> is missing"; exit 1; }
	@case "$(FILE)" in *tests/test_*.py) uv run pytest -q "$(FILE)";; *) $(MAKE) test-unit;; esac

test-one:
	@test -n "$(NAME)" || { echo "test-one: NAME=<test name> is missing"; exit 1; }
	uv run pytest -k "$(NAME)"

test-integration:
	uv run pytest -q tests/test_web.py

test-e2e:
	uv run pytest -q tests/test_page.py

.PHONY: scan-secrets scan-deps scan-code

# the history, then every file of the tree that git does not ignore
scan-secrets:
	gitleaks git --redact --no-banner .
	@git -c core.quotePath=false ls-files --cached --others --exclude-standard | { red=0; while IFS= read -r f; do test -f "$$f" || continue; gitleaks dir --redact --no-banner --log-level warn "$$f" || red=1; done; exit $$red; }

scan-deps:
	osv-scanner scan source --lockfile uv.lock --lockfile package-lock.json

scan-code:
	uv run semgrep scan --error --metrics=off --config p/python --config p/javascript haushalt

.PHONY: services-up

services-up:
	@echo "services-up: no service has to run"
