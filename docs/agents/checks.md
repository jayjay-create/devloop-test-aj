---
runner: make
all: check
---

<!-- devloop: 0.242.0 508737215 -->
# Checks

| Class | Per-file | Whole | Files | Duration | Blocking | Status |
|---|---|---|---|---|---|---|
| format | fmt-file | fmt | haushalt/**/*.py,tests/**/*.py,haushalt/page/*.js,haushalt/page/*.css | <1s | yes | filled |
| lint | lint-file | lint | haushalt/**/*.py,tests/**/*.py,haushalt/page/*.js,haushalt/page/*.css | <1s | yes | filled |
| types | - | types | haushalt/**/*.py,tests/**/*.py | 2s | yes | filled |
| unit | test-file | test-unit | haushalt/**/*.py,tests/**/*.py,helper/**/*.swift | 35s | yes | filled |
| integration | - | test-integration | haushalt/**/*.py,tests/**/*.py | 1s | yes | filled |
| end-to-end | - | test-e2e | haushalt/**,tests/**/*.py | 45s | yes | filled |
| secrets | - | scan-secrets | - | 1s | yes | filled |
| dependencies | - | scan-deps | uv.lock,package-lock.json | 2s | no | filled |
| code-security | - | scan-code | haushalt/** | 10s | no | filled |

## Running a single test

make test-one NAME=<test name>

## What these checks do not cover

- The types of the page code (too small for a type checker).
- `dependencies` and `code-security` ask an outside service and block nothing.
- Vulnerabilities listed in `osv-scanner.toml`, in packages that only the tool
  of `code-security` brings along.
- The Swift helper in `helper/`: no format, lint or type check, and CI cannot
  compile it. A unit test reads its source. On a Mac with `swiftc`,
  `tests/test_helper_process.py` builds and starts it and asks for no access,
  and CI skips it; `tests/test_helper_mac.py` runs it against Reminders only
  with `HAUSHALT_MAC_TEST=1`.

## Services that must be running

make services-up
