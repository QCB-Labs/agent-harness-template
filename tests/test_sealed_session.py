"""While the operator's sealed-session marker stands, the
harness takes no writes. Reads still work and are logged as sealed. Invented
memory only."""
import ast
from pathlib import Path

import pytest

from tools import harness_mcp as h, names, stop_marker
from tests.test_card_harness import repo, _reads

ROOT = Path(__file__).resolve().parents[1]

# Tools that write nothing, or must work under any marker (raise_stop).
NOT_WRITERS = {"raise_stop", "wake_status", "commit_status", "help", "compute_route",
               "query_almanac", "list_continents", "recall", "recover_unrecorded"}


def seal(root):
    (root / h.SEALED_MARKER).parent.mkdir(parents=True, exist_ok=True)
    (root / h.SEALED_MARKER).touch()


def tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in root.rglob("*") if p.is_file() and "card-reads" not in p.name}


def _tools(path):
    found = {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.FunctionDef):
            names = [ast.unparse(d) for d in node.decorator_list]
            if any(n.startswith("mcp.tool") for n in names):
                found[node.name] = names
    return found


@pytest.mark.parametrize("server", ["harness_mcp.py"])
def test_every_writing_tool_is_guarded(server):
    for name, decorators in _tools(ROOT / "tools" / server).items():
        if name.startswith(("read_", "browse_", "inspect_", "list_", "search_")) or name in NOT_WRITERS:
            continue
        assert any("refuse_when_stopped" in d or "refuse_when_sealed" in d for d in decorators), name


def test_a_writer_refuses_and_changes_nothing_while_sealed(repo):
    seal(repo)
    before = tree(repo)
    assert h.append_lesson("Made-up lesson.") == stop_marker.SEALED_REFUSAL
    assert tree(repo) == before


def test_the_journal_refuses_and_burns_no_wake_number(repo, monkeypatch):
    saved = []
    monkeypatch.setattr(h, "_save_budget", saved.append)
    seal(repo)
    before = tree(repo)
    assert h.write_journal("Made-up entry.") == stop_marker.SEALED_REFUSAL
    assert tree(repo) == before and saved == []


def test_commit_wake_refuses_with_its_structured_answer(repo):
    seal(repo)
    result = h.commit_wake(files=[names.rel("lessons")], summary="Example")
    assert result == {"status": "REFUSED", "reason": stop_marker.SEALED_REFUSAL}


def test_reads_still_work_and_log_as_sealed(repo):
    seal(repo)
    assert h.read_lessons()
    assert _reads(repo)[-1]["session"] == "sealed"


def test_stop_comes_first_and_writes_return_after_the_seal(repo):
    seal(repo)
    (repo / "STOP.md").write_text("stop\n", encoding="utf-8")
    assert h.append_lesson("Made-up lesson.") == stop_marker.REFUSAL
    (repo / "STOP.md").unlink()
    (repo / h.SEALED_MARKER).unlink()
    assert h.append_lesson("Made-up lesson.") != stop_marker.SEALED_REFUSAL
    assert "Made-up lesson." in (repo / names.rel("lessons")).read_text(encoding="utf-8")


def test_an_unreadable_seal_refuses(repo, monkeypatch):
    def broken(root):
        raise PermissionError("simulated")
    monkeypatch.setattr(stop_marker, "sealed_present", broken)
    assert h.append_lesson("Made-up lesson.") == stop_marker.SEALED_CHECK_FAILURE


def test_a_file_where_the_private_folder_should_be_is_not_a_seal(repo, monkeypatch):
    """Linux reports a file in the path as NotADirectoryError, Windows as not found.
    Either way no marker can stand there, so writes go on."""
    real_lstat = Path.lstat

    def linux_lstat(self, *args, **kwargs):
        if self.name == "sealed-session":
            raise NotADirectoryError(20, "Not a directory", str(self))
        return real_lstat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "lstat", linux_lstat)
    assert stop_marker.sealed_present(repo) is False
    assert not h.append_lesson("Made-up lesson.").startswith("REFUSED")
