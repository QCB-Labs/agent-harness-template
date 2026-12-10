"""The pre-tool hook must pass non-ASCII arguments through unchanged.

The hook once read stdin with the Windows code page, so a thread title with
an em dash reached read_thread as mojibake and was refused, and journal
entries were written with "â€”".
"""
import json
import os
import subprocess
import sys
from pathlib import Path

from tools import names

HOOK = Path(__file__).resolve().parents[1] / "tools" / "session_context_hook.py"
CONVERSATION = "3f2b8c1e-5a4d-4e6f-9b7a-0c1d2e3f4a5b"
TEXT = "Florence (#50) — The Museum (Places 1436–1441) café «» ☃"


def run_hook(payload: dict, encoding_env: str | None = None) -> dict:
    env = dict(os.environ)
    env.pop("PYTHONUTF8", None)
    env.pop("PYTHONIOENCODING", None)
    if encoding_env:
        env["PYTHONIOENCODING"] = encoding_env
    done = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                          capture_output=True, env=env, check=True)
    return json.loads(done.stdout.decode("utf-8"))


def lazy_call(tool: str, args: dict) -> dict:
    return {"conversationId": CONVERSATION,
            "toolCall": {"name": "call_mcp_tool",
                         "args": {"ServerName": "harness", "ToolName": tool,
                                  "Arguments": json.dumps(args, ensure_ascii=False)}}}


def test_metered_reader_title_survives_the_rewrite():
    result = run_hook(lazy_call(names.tool("read_thread"), {"title": TEXT}))
    assert result["decision"] == "allow"
    assert result["overwrite"]["Arguments"]["title"] == TEXT
    assert result["overwrite"]["Arguments"]["_conversationId"] == CONVERSATION


def test_journal_text_survives_the_rewrite():
    result = run_hook(lazy_call(names.tool("write_journal"), {"content": TEXT}))
    assert result["overwrite"]["Arguments"]["content"] == TEXT


def test_operator_message_survives_under_a_legacy_code_page():
    # Force the old failure mode: a text stdin decoded as cp1252.
    result = run_hook(lazy_call(names.tool("write_operator_message"), {"body": TEXT}), encoding_env="cp1252")
    assert result["overwrite"]["Arguments"]["body"] == TEXT


def test_untouched_tools_still_allow_without_overwrite():
    result = run_hook(lazy_call("say", {"text": TEXT}))
    assert result == {"decision": "allow"}
