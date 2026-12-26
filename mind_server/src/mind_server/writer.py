"""Lifetime OS lock shared by every configuration using a ledger directory."""
import os
from pathlib import Path


class WriterLockTaken(ValueError):
    pass


class WriterLock:
    def __init__(self, root, *, existing=False):
        self.path = Path(root).resolve() / '.writer.lock'
        if not existing:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.stream = self.path.open('r+b' if existing else 'a+b')
        try:
            if os.name == 'nt':
                import msvcrt
                self.stream.seek(0)
                msvcrt.locking(self.stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            self.stream.close()
            raise WriterLockTaken(f'Writer lock is taken: {self.path}') from error

    def close(self):
        if not self.stream.closed:
            self.stream.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
