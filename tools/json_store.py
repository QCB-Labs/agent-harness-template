"""Local JSON store reads and atomic replacement."""
from collections.abc import Callable
import json
import os
from pathlib import Path
import tempfile


class StoreReadError(ValueError):
    """An existing store could not be read safely."""


def read_store(path: Path, key: str) -> dict[str, object] | None:
    try:
        with path.open(encoding="utf-8") as stream:
            data = json.load(stream)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise StoreReadError(f"Cannot read {path}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get(key), dict):
        raise StoreReadError(f"Cannot read {path}: expected a JSON object with a '{key}' object.")
    return data


def load_store(path: Path, key: str, default: Callable[[], dict[str, object]],
               *, for_update: bool = False) -> dict[str, object]:
    try:
        data = read_store(path, key)
    except StoreReadError as exc:
        if for_update:
            raise
        if exc.__cause__ is not None and not isinstance(exc.__cause__, (OSError, json.JSONDecodeError)):
            raise exc.__cause__ from None
        return default()
    return default() if data is None else data


def save_store(path: Path, key: str, data: dict[str, object]) -> None:
    # A full replacement must also preserve corrupt input.
    read_store(path, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent,
            prefix=f".{path.name}.", suffix=".tmp", delete=False,
        ) as stream:
            temp_path = Path(stream.name)
            stream.write(json.dumps(data, indent=2))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
