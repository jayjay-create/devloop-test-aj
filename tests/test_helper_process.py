"""The built helper as a process, on a Mac with swiftc. No test asks for access.

The only request sent has an unknown operation, which reaches no reminder.
"""

import contextlib
import ctypes
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform != "darwin" or shutil.which("swiftc") is None,
    reason="needs a Mac with swiftc",
)

HELPER = Path(__file__).parent.parent / "helper"


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    program = tmp_path_factory.mktemp("helper") / "reminders"
    command = ["swiftc", "-o", str(program), str(HELPER / "reminders.swift")]
    for part in ("-sectcreate", "__TEXT", "__info_plist", str(HELPER / "Info.plist")):
        command += ["-Xlinker", part]
    subprocess.run(command, check=True, timeout=600)
    return program


def responsible_for(pid: int) -> int:
    """The process macOS holds responsible, whose text a prompt would show."""
    return ctypes.CDLL(None).responsibility_get_pid_responsible_for_pid(pid)


# The second one carries the mark of the new start from somewhere else.
@pytest.mark.parametrize(
    "inherited", [{}, {"HAUSHALT_OWN_PROCESS": "1"}], ids=["clean", "inherited mark"]
)
def test_the_helper_is_responsible_for_itself_and_still_answers(built, inherited):
    helper = subprocess.Popen(
        [built],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env={**os.environ, **inherited},
        start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 30
        while responsible_for(helper.pid) != helper.pid and time.monotonic() < deadline:
            assert helper.poll() is None, "the helper ended without being asked"
            time.sleep(0.05)
        assert responsible_for(helper.pid) == helper.pid
        request = json.dumps({"op": "no_such_op"}).encode()
        answer, _ = helper.communicate(request, timeout=30)
        # An unreadable or lost request is `bad_request` too, with another message.
        assert json.loads(answer)["message"] == "unknown op"
        assert helper.returncode == 0
    finally:
        # The whole group: a helper that starts itself anew each time leaves others.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(helper.pid, signal.SIGKILL)
        helper.communicate(timeout=30)
