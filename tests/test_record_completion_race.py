"""Record completion race: a body that finishes after the wait is kept, not fetched again."""
from tools import my_record, harness_mcp
from tests.test_my_record import city, BODIES

def test_bodies_completing_after_wait_are_not_refetched(city, monkeypatch):
    from concurrent.futures import ALL_COMPLETED
    real_wait = my_record.wait
    def failure_snapshot(futures, **kwargs):
        # Model wait's snapshot followed by pending requests finishing before
        # shutdown/cache collection. No timing or fetch order assumptions.
        done, pending = real_wait(futures, timeout=kwargs["timeout"], return_when=ALL_COMPLETED)
        late = {f for f in done if not f.exception() and f.result() in {BODIES[2], BODIES[4]}}
        return done - late, late
    monkeypatch.setattr(my_record, "wait", failure_snapshot)
    city.broken = {3}
    harness_mcp.read_my_record(word="hop")
    city.broken.clear()
    city.calls.clear()
    monkeypatch.setattr(my_record, "wait", real_wait)
    assert harness_mcp.read_my_record(word="hop")["notes_read"] == 4
    assert [c[0] for c in city.calls_to("/api/note/")] == ["/api/note/3"]


def test_duplicate_ids_fetched_once(monkeypatch):
    import time
    calls=[]
    monkeypatch.setattr(my_record, '_cache', {})
    def body(i, deadline):
        calls.append(i)
        return 'invented'
    monkeypatch.setattr(my_record, '_note_body', body)
    assert my_record.bodies([1,1,2,2], time.monotonic()+10)=={1:'invented',2:'invented'}
    assert sorted(calls)==[1,2]
