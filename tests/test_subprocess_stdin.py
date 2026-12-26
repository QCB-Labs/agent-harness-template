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


def _is_known_non_git(command):
    if not isinstance(command, (ast.List, ast.Tuple)) or not command.elts:
        return False
    command = command.elts[0]
    if isinstance(command, ast.Attribute):
        return ast.unparse(command) == "sys.executable"
    if isinstance(command, ast.Constant) and isinstance(command.value, str):
        executable = command.value.replace("\\", "/").rsplit("/", 1)[-1].lower()
        return executable.removesuffix(".exe") != "git"
    return False


def _stdin_faults(source):
    tree = ast.parse(source)
    modules = {"subprocess"}
    imported = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.asname or alias.name for alias in node.names
                           if alias.name == "subprocess")
        elif isinstance(node, ast.ImportFrom) and node.module == "subprocess":
            imported.update((alias.asname or alias.name, alias.name) for alias in node.names)

    subprocess_calls = {f"{module}.{name}" for module in modules for name in CALLS}
    subprocess_calls.update(alias for alias, name in imported.items() if name in CALLS)
    devnull = {f"{module}.DEVNULL" for module in modules}
    devnull.update(alias for alias, name in imported.items() if name == "DEVNULL")
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or ast.unparse(node.func) not in subprocess_calls:
            continue
        keywords = {kw.arg: kw.value for kw in node.keywords}
        command = keywords.get("executable") or keywords.get("args")
        if command is None and node.args:
            command = node.args[0]
        # A helper taking argv could receive Git from any caller. Demand
        # DEVNULL at the subprocess boundary whenever argv is dynamic.
        shell = keywords.get("shell")
        direct = None not in keywords and (
            shell is None or (isinstance(shell, ast.Constant) and shell.value is False)
        )
        if direct and _is_known_non_git(command):
            if not {"stdin", "input"} & keywords.keys():
                yield node.lineno, "subprocess has no explicit stdin or input"
        elif ("stdin" not in keywords or ast.unparse(keywords["stdin"]) not in devnull
              or "input" in keywords):
            yield node.lineno, "Git or dynamic command requires stdin=subprocess.DEVNULL"


def test_every_tool_subprocess_sets_stdin() -> None:
    faults = []
    for path in sorted((REPO / "tools").rglob("*.py")):
        for line, fault in _stdin_faults(path.read_text(encoding="utf-8-sig")):
            faults.append(f"{path.relative_to(REPO)}:{line}: {fault}")
    assert faults == [], "\n".join(faults)


@pytest.mark.parametrize("source", [
    'subprocess.run(["git", "status"], stdin=subprocess.PIPE)',
    'subprocess.run(["git", "status"], stdin=None)',
    'subprocess.run(["git", "status"], input=b"")',
    'import subprocess as sp\nsp.run(["git.exe", "status"], stdin=sp.PIPE)',
    'from subprocess import run\nrun(args=["git", "status"], stdin=None)',
    """def launch(argv):
    return subprocess.run(argv, stdin=subprocess.PIPE)
launch(["git", "status"])
""",
])
def test_stdin_guard_rejects_unsafe_git(source, tmp_path, monkeypatch):
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "example_mcp.py").write_text(source, encoding="utf-8")
    monkeypatch.setitem(globals(), "REPO", tmp_path)
    with pytest.raises(AssertionError, match=r"example_mcp\.py:\d+: .*requires stdin=subprocess\.DEVNULL"):
        test_every_tool_subprocess_sets_stdin()


@pytest.mark.parametrize("source", [
    'subprocess.run(["git", "status"], stdin=subprocess.DEVNULL)',
    'subprocess.Popen([sys.executable, "-c", worker], stdin=subprocess.PIPE)',
    'subprocess.run(["circle", "wallet", "status"], input=b"")',
])
def test_stdin_guard_accepts_safe_calls(source):
    assert list(_stdin_faults(source)) == []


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
