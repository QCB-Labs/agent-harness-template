"""Tool subprocesses must not inherit the MCP server's stdin.

The harness talks to Antigravity over stdin/stdout. On Windows, a git child
that inherits the stdin pipe while the server has a read pending on it stalls
until the host writes again. Every call that reached `commit_scope._git`
from inside the server once waited the host's full 3-minute deadline this way.
"""
from __future__ import annotations

import ast
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
CALLS = {"run", "Popen", "call", "check_call", "check_output"}


def test_every_tool_subprocess_sets_stdin() -> None:
    missing = []
    for path in sorted((REPO / "tools").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in CALLS
                    and isinstance(node.func.value, ast.Name) and node.func.value.id == "subprocess"
                    and not any(k.arg in {"stdin", "input"} for k in node.keywords)):
                missing.append(f"{path.name}:{node.lineno}")
    assert missing == []


@pytest.mark.skipif(sys.platform != "win32", reason="the stall is a Windows pipe behaviour")
def test_git_does_not_stall_while_the_server_reads_stdin(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, stdin=subprocess.DEVNULL)
    child = textwrap.dedent(f"""
        import sys, threading
        sys.path.insert(0, {str(REPO)!r})
        from tools import commit_scope
        # Like the MCP server: a read pending on the host pipe the whole time.
        threading.Thread(target=sys.stdin.buffer.read, args=(1,), daemon=True).start()
        import time; time.sleep(0.5)
        commit_scope._git("-C", {str(tmp_path)!r}, "status", "--porcelain")
        print("done", flush=True)
        import os; os._exit(0)
    """)
    process = subprocess.Popen([sys.executable, "-c", child], stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    # stdin stays open and silent, as the host's is while it waits for an answer.
    try:
        process.wait(timeout=20)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        pytest.fail("git stalled on the inherited stdin pipe")
    finally:
        process.stdin.close()
    assert process.stdout.read().strip() == b"done", process.stderr.read().decode(errors="replace")
