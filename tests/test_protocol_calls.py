"""Every tool call the agent is shown must be one it can make as written.

The wake protocol and the messages the tools print are instructions. A call
written there with an unnamed argument, a wrong argument name or a missing
required one fails when the agent copies it.
"""
import ast
import asyncio
import re
from pathlib import Path

import pytest

from tools import harness_mcp

ROOT = Path(__file__).resolve().parents[1]
SERVERS = {"harness": harness_mcp}


def _registry() -> dict[str, dict[str, dict[str, set[str]]]]:
    registry: dict[str, dict[str, dict[str, set[str]]]] = {}
    for prefix, module in SERVERS.items():
        registry[prefix] = {
            tool.name: {
                "all": set(tool.inputSchema.get("properties", {})),
                "required": set(tool.inputSchema.get("required", []) or []),
            }
            for tool in asyncio.run(module.mcp.list_tools())
        }
    return registry


REGISTRY = _registry()
# Validate messages against the local server registry.
ANY_TOOL = {
    name: spec
    for prefix in REGISTRY
    for name, spec in REGISTRY[prefix].items()
}


# Quoted values and angle-bracket placeholders can contain delimiter characters.
TOKENS = re.compile(r""" "(?:\\.|[^"\\])*" | '(?:\\.|[^'\\])*' | <[^<>\n]*> | [()[\]{},] """,
                    re.VERBOSE | re.DOTALL)
CLOSERS = {"(": ")", "[": "]", "{": "}"}


def _outer_delimiters(text, start=0):
    expected = []
    for token in TOKENS.finditer(text, start):
        value = token.group()
        if value in CLOSERS:
            expected.append(CLOSERS[value])
        elif expected and value == expected[-1]:
            expected.pop()
        elif not expected and value in {",", ")"}:
            yield token


def _arguments(inside: str) -> list[str]:
    """Split a bracketed argument list on commas that are not nested."""
    parts = []
    start = 0
    for token in _outer_delimiters(inside):
        if token.group() == ",":
            parts.append(inside[start:token.start()].strip())
            start = token.end()
    if inside[start:].strip():
        parts.append(inside[start:].strip())
    return parts


def _problems(name: str, inside: str, spec: dict[str, set[str]]) -> list[str]:
    problems, named = [], set()
    for argument in _arguments(inside):
        match = re.match(r"^(\w+)\s*=", argument)
        if not match:
            problems.append(f"argument `{argument}` has no name")
            continue
        parameter = match.group(1)
        if parameter in named:
            problems.append(f"`{parameter}` is repeated in {name}")
        if parameter not in spec["all"]:
            problems.append(f"`{parameter}` is not a parameter of {name}")
        named.add(parameter)
    missing = spec["required"] - named
    if missing:
        problems.append(f"required {sorted(missing)} not shown")
    return problems


# The protocol and every skill the agent can open: a call shown in either must be
# one it can make as written.
PROTOCOL_FILES = ["AGENTS.md"] + sorted(
    path.relative_to(ROOT).as_posix() for path in (ROOT / ".agents" / "skills").glob("*/SKILL.md"))

PROTOCOL_NAME = re.compile(r"\b(harness|market|square)\.([a-z_]\w*)(\s*\()?")
MESSAGE_NAME = re.compile(
    r"\b(?:(harness|market|square)\.)?(" + "|".join(sorted(ANY_TOOL)) + r")(\()"
)


def _shown_calls(text, names):
    for match in names.finditer(text):
        if match[3] is None:
            yield match, None
            continue
        start = match.end()
        for token in _outer_delimiters(text, start):
            if token.group() == ")":
                yield match, text[start:token.start()]
                break
        else:
            yield match, None


def _protocol_calls():
    for relative in PROTOCOL_FILES:
        text = (ROOT / relative).read_text(encoding="utf-8")
        for match, inside in _shown_calls(text, PROTOCOL_NAME):
            # Square and Market are external servers, like the city.
            if match[1] not in REGISTRY:
                continue
            if match[3] and inside is None:
                problems = ["unclosed call"]
            elif inside is not None and match[2] in REGISTRY[match[1]]:
                problems = _problems(match[2], inside, REGISTRY[match[1]][match[2]])
            else:
                problems = []
            yield relative, text.count("\n", 0, match.start()) + 1, match[1], match[2], problems


def _message_strings(tree):
    fragments = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if ast.get_docstring(node) is None:
            continue
        # FastMCP publishes tool docstrings as descriptions. Other docstrings
        # describe implementation details and may contain Python declarations.
        decorators = getattr(node, "decorator_list", [])
        if not any(isinstance(d, ast.Call) and ast.unparse(d.func) == "mcp.tool" for d in decorators):
            fragments.add(id(node.body[0].value))
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            fragments.update(id(value) for value in node.values)
            yield node.lineno, "".join(
                value.value if isinstance(value, ast.Constant) else "<value>"
                for value in node.values
            )
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in fragments:
            yield node.lineno, node.value


def _message_calls():
    for path in sorted((ROOT / "tools").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for line, message in _message_strings(tree):
            for match, inside in _shown_calls(message, MESSAGE_NAME):
                server = match[1] or path.stem.removesuffix("_mcp")
                if server not in REGISTRY:
                    server = "harness"
                spec = REGISTRY[server].get(match[2], ANY_TOOL[match[2]])
                yield path.relative_to(ROOT).as_posix(), line, match[2], inside, spec


def test_protocol_names_only_tools_that_exist():
    unknown = [
        f"{relative}:{line} {prefix}.{name}"
        for relative, line, prefix, name, _ in _protocol_calls()
        if name not in REGISTRY[prefix]
    ]
    assert unknown == []


def test_protocol_calls_can_be_made_as_written():
    faults = []
    for relative, line, prefix, name, problems in _protocol_calls():
        for problem in problems:
            faults.append(f"{relative}:{line} {prefix}.{name}: {problem}")
    assert faults == [], "\n".join(faults)


def test_every_skill_is_checked():
    assert {".agents/skills/spending/SKILL.md", ".agents/skills/starting-mail/SKILL.md"} <= set(PROTOCOL_FILES)


def test_tool_messages_show_calls_that_can_be_made_as_written():
    faults = []
    for relative, line, name, inside, spec in _message_calls():
        problems = ["unclosed call"] if inside is None else _problems(name, inside, spec)
        for problem in problems:
            faults.append(f"{relative}:{line} {name}({inside}): {problem}")
    assert faults == [], "\n".join(faults)


@pytest.mark.parametrize(
    "inside, expected",
    [
        ('card_id="<id>"', []),
        ("<id>", ["argument `<id>` has no name", "required ['card_id'] not shown"]),
        ('wrong="x"', ["`wrong` is not a parameter of read_card", "required ['card_id'] not shown"]),
        ("", ["required ['card_id'] not shown"]),
    ],
)
def test_the_checker_itself(inside, expected):
    assert _problems("read_card", inside, REGISTRY["harness"]["read_card"]) == expected


@pytest.mark.parametrize("text, expected", [
    ("harness.read_card(\nwrong=1\n)", "wrong.*not a parameter"),
    ("harness.read_card(card_id=harness.read_card(wrong=1))", "wrong.*not a parameter"),
    ('harness.read_card(card_id="(x, y)", card_id="z")', "card_id.*repeated"),
])
def test_shown_calls_reject_bad_arguments(text, expected, tmp_path, monkeypatch):
    protocol = tmp_path / "protocol.md"
    protocol.write_text(text, encoding="utf-8")
    monkeypatch.setitem(globals(), "PROTOCOL_FILES", [protocol])
    with pytest.raises(AssertionError, match=expected):
        test_protocol_calls_can_be_made_as_written()


def test_message_guard_reads_interpolated_examples_from_extracted_modules(tmp_path, monkeypatch):
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "extracted.py").write_text(
        'message = f"""read_card(\nwrong={value})"""', encoding="utf-8"
    )
    monkeypatch.setitem(globals(), "ROOT", tmp_path)
    with pytest.raises(AssertionError, match=r"extracted\.py:1 .*wrong.*not a parameter"):
        test_tool_messages_show_calls_that_can_be_made_as_written()
