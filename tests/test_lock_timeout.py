"""Lock timeout in the harness: a held lock gives up with a busy error naming the holder."""
import threading

import pytest

from tools import harness_mcp


def test_held_lock_times_out_with_busy(monkeypatch):
    monkeypatch.setattr(harness_mcp, "LOCK_WAIT_SECONDS", 0.2)
    lock = harness_mcp._TimedLock("cards")
    held, done = threading.Event(), threading.Event()

    def holder():
        with lock:
            held.set()
            done.wait(5)

    t = threading.Thread(target=holder)
    t.start()
    held.wait(5)
    with pytest.raises(harness_mcp.LockBusy, match="held by holder"):
        with lock:
            pass
    done.set()
    t.join()
    with lock:  # free again after the holder leaves
        assert lock.holder is not None
    assert lock.holder is None and not lock.locked()


def test_normal_lock_use_still_works():
    lock = harness_mcp._file_lock("test-normal")
    with lock:
        assert lock.locked()
    assert lock.acquire(blocking=False)
    lock.release()
    assert not lock.locked()
