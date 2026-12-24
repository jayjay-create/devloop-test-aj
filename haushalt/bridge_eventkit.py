"""The real bridge: one run of the Swift helper for each call.

This is the only module that starts the helper.
"""

import json
import subprocess
from pathlib import Path

# The first request for access waits for a person to answer the prompt.
ACCESS_TIMEOUT = 300


def _failed(message: str, stderr: bytes | None) -> dict:
    said = (stderr or b"").decode(errors="replace").strip()
    if said:
        message = f"{message}: {said}"
    return {"ok": False, "error": "failed", "message": message}


class EventKitBridge:
    def __init__(self, helper: Path, timeout: float = 60) -> None:
        self._helper = helper
        self._timeout = timeout

    def call(self, request: dict) -> dict:
        timeout = self._timeout
        if request.get("op") == "request_access":
            timeout = max(timeout, ACCESS_TIMEOUT)
        try:
            # The program is the path the tool itself passes in, never request
            # data, and there is no shell.
            # nosemgrep: python.django.security.injection.command.subprocess-injection.subprocess-injection
            done = subprocess.run(
                [self._helper],
                input=json.dumps(request).encode(),
                capture_output=True,
                timeout=timeout,
                check=True,
            )
        except OSError as error:
            # not started at all: the path to the helper is wrong
            return {"ok": False, "error": "no_helper", "message": str(error)}
        except subprocess.SubprocessError as error:
            return _failed(str(error), getattr(error, "stderr", None))
        try:
            answer = json.loads(done.stdout)
        except ValueError as error:
            return _failed(str(error), done.stderr)
        if not isinstance(answer, dict) or "ok" not in answer:
            return _failed("unreadable answer", done.stderr)
        return answer
