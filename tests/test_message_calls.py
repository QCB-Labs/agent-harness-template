"""Recovery calls across every tool source, including interpolated messages."""
import ast
import re
import pytest
from tools import names
from tests.test_protocol_calls import ROOT, ANY_TOOL, _problems


def shown_calls(text):
    # Scan call syntax independently of registered names so typos cannot vanish.
    pattern = r'(?i)\bcall\s+(?:(?:harness|market|square)\.)?([a-z_]\w*)\s*\('
    starts = list(re.finditer(pattern, text))
    for match in starts:
        start = match.end()
        depth, quote, escaped = 1, None, False
        for end in range(start, len(text)):
            char = text[end]
            if quote:
                if char == quote and not escaped:
                    quote = None
                escaped = char == '\\' and not escaped
            elif char in '\"\'':
                quote = char
            elif char == '(':
                depth += 1
            elif char == ')':
                depth -= 1
                if not depth:
                    yield match.group(1), text[start:end]
                    break
        else:
            yield match.group(1), None


def message_examples():
    from tools import threads
    for text in threads.CALLS.values():
        for name, args in shown_calls('call ' + text):
            yield 'threads.py', 0, name, args
    for path in sorted((ROOT / 'tools').glob('*.py')):
        tree = ast.parse(path.read_text(encoding='utf-8-sig'))
        joined_constants = {id(n.value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body and isinstance(n.body[0], ast.Expr) for n in [n.body[0]] if isinstance(n.value, ast.Constant)}
        for node in ast.walk(tree):
            if isinstance(node, ast.JoinedStr):
                joined_constants.update(id(v) for v in node.values if isinstance(v, ast.Constant))
                text = ''.join(v.value if isinstance(v, ast.Constant) else '<value>' for v in node.values)
                for name, args in shown_calls(text):
                    yield path.name, node.lineno, name, args
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in joined_constants:
                for name, args in shown_calls(node.value):
                    yield path.name, node.lineno, name, args


@pytest.mark.parametrize('source,line,name,args', list(message_examples()))
def test_recovery_call_schema(source, line, name, args):
    # Messages name tools by function; the naming scheme renders them on the way out.
    name = name if name in ANY_TOOL else names.tool(name)
    assert name in ANY_TOOL, f'{source}:{line}: unknown recovery call {name}'
    assert args is not None, f'{source}:{line}: unparsed recovery call {name}'
    assert _problems(name, args, ANY_TOOL[name]) == []


@pytest.mark.parametrize('text,expected', [
    ('call invented_tool(x=1)', [('invented_tool', 'x=1')]),
    ('call recall(tags=["a", "b"])', [('recall', 'tags=["a", "b"]')]),
    ('call read_card(\ncard_id="x")', [('read_card', '\ncard_id="x"')]),
    ('call recall(tags=[', [('recall', None)]),
])
def test_recovery_scanner(text, expected):
    assert list(shown_calls(text)) == expected

