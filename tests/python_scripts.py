"""Stand-in programs for tests: scripts that run under the interpreter running the suite."""

from __future__ import annotations

import sys


def python_shebang() -> str:
    """The first two lines of a script that this very Python runs.

    WHY not `#!<python>`: the kernel splits a shebang at its first space, so a
    checkout whose path holds one ("My Projects/app/.venv/bin/python") fails to
    run its stand-ins with "bad interpreter". The shell line below survives any
    path: sh runs `exec <python> <script>`, and Python reads the same line as a
    string literal.
    """
    return f"#!/bin/sh\n''''exec \"{sys.executable}\" \"$0\" \"$@\" # '''\n"
