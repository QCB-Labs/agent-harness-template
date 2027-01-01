from pathlib import Path
from process_check import unsafe_calls


def test_package_process_stdin():
    root = Path(__file__).parents[1]
    failures = [(str(path.relative_to(root)), line, function)
                for directory in ('src', 'tests') for path in (root / directory).rglob('*.py')
                for line, function in unsafe_calls(path.read_text(encoding='utf-8'))]
    assert failures == []


def test_unsafe_fixture_is_flagged():
    path = Path(__file__).parent / 'fixtures' / 'unsafe_processes.txt'
    failures = unsafe_calls(path.read_text())
    assert [line for line, _ in failures] == list(range(7, 24))


def test_safe_calls_and_empty_package():
    assert unsafe_calls('value = 1') == []
    assert unsafe_calls('''
import subprocess as sp
from subprocess import DEVNULL as closed, run as launch
import asyncio as aio
sp.run(['x'], stdin=sp.DEVNULL)
launch(['x'], input=b'')
sp.Popen(['x'], stdin=closed)
aio.create_subprocess_exec('x', stdin=closed)
aio.create_subprocess_shell('x', stdin=closed)
''') == []
