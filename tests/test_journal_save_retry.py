"""Interrupted journal saves retain all original and recovery text."""
import pytest
from tools import harness_mcp as h, names
from tests.test_interrupted_writes import disk


def test_budget_failure_retry_retains_memory(disk, monkeypatch):
    original=h._save_budget
    def fail(data):
        raise PermissionError('invented interrupted budget')
    monkeypatch.setattr(h, '_save_budget', fail)
    with pytest.raises(PermissionError):
        h.write_journal('First invented complete log')
    logs=disk['root']/names.rel('journal')
    before={p:p.read_bytes() for p in logs.rglob('*.md')}
    assert len(before)==2
    monkeypatch.setattr(h, '_save_budget', original)
    second=h.write_journal('Second invented log')
    assert second.split('/')[-1].startswith(names.wake_id(102)+'-')
    assert all(p.read_bytes()==data for p,data in before.items())
    assert (logs/second).read_text(encoding='utf-8')=='Second invented log'
