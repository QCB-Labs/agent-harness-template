"""Choose the operator hook's staged privacy check or full test suite."""
from __future__ import annotations

import re
import subprocess

from tools import outgoing_check, names


MEMORY_FILES = frozenset({names.rel("goals"), names.rel("goals_archive"), "budget.json"})
MEMORY_PREFIXES = (names.dir_name("memory") + "/",)

# A mail message ID in angle brackets, e.g. <CAB+5PV...=x7Q@mail.gmail.com>.
# The memory already holds some, and they are not addresses. To tell one from
# an address written as "Name <someone@site.org>", the part before the @ must
# be long (16 or more) and hold a digit or one of = + $ %.
_BRACKETED = re.compile(r"<([^<>\s@]+)@([^<>\s@]+)>")
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def _is_message_id(local: str) -> bool:
    return len(local) >= 16 and re.search(r"[0-9=+$%]", local) is not None


def _without_message_ids(line: str) -> str:
    return _BRACKETED.sub(
        lambda m: " " if _is_message_id(m.group(1)) else m.group(0), line)


def _added_lines(path: str) -> list[tuple[int, str]]:
    """The lines this commit adds to one staged file, with their line numbers."""
    diff = _git("diff", "--cached", "-U0", "--no-renames", "--no-color",
                "--no-ext-diff", "--", path).decode("utf-8", errors="replace")
    added, number = [], 0
    for line in diff.splitlines():
        hunk = _HUNK.match(line)
        if hunk:
            number = int(hunk.group(1))
        elif line.startswith("+") and not line.startswith("+++ "):
            added.append((number, line[1:]))
            number += 1
    return added


def _email_hits(path: str) -> list[str]:
    # Only what this commit adds: old lines are already public, and some of
    # them hold message IDs. Only addresses count; the hit never shows one.
    return [f"{path}:{number}: email address"
            for number, line in _added_lines(path)
            if outgoing_check._check_emails(_without_message_ids(line))]


def _git(*arguments: str) -> bytes:
    return subprocess.run(
        ["git", *arguments], check=True, capture_output=True,
        # Never inherit the MCP server's stdin: on Windows a child holding the
        # host pipe stalls until the host writes again (a recall once hung 3 minutes).
        stdin=subprocess.DEVNULL,
    ).stdout


def _paths(data: bytes) -> list[str]:
    if not data:
        return []
    if not data.endswith(b"\0"):
        raise ValueError("incomplete git output")
    return data[:-1].decode("utf-8").split("\0")


def _check() -> int:
    # Disable rename detection so both the removed source and added target
    # participate, irrespective of repository diff configuration.
    arguments = ("diff", "--cached", "--name-only", "-z", "--no-renames")
    paths = _paths(_git(*arguments))
    if not paths:
        print("full suite: nothing staged")
        return 2
    for path in paths:
        if path not in MEMORY_FILES and not path.startswith(MEMORY_PREFIXES):
            print(f"full suite: {path}")
            return 2

    deleted = set(_paths(_git(*arguments, "--diff-filter=D")))
    patterns = outgoing_check.load_private_patterns()  # once per run
    failed = patterns is None
    hits = []
    for path in paths:
        if path in deleted:
            continue
        content = _git("show", f":{path}")
        try:
            if b"\x00" in content:
                # UTF-16 without a byte-order mark decodes as UTF-8 with NULs
                # between the letters, and hides every word from the checks.
                raise UnicodeError("NUL byte")
            text = content.decode("utf-8")
        except UnicodeError:
            # Text that can't be read can't be checked: refuse, never pass.
            hits.append(f"{path}: not UTF-8 text, cannot be checked")
            continue
        secret_hits = outgoing_check.live_secret_hits(path, text)
        secret_locations = {hit.rsplit(" matches secret pattern ", 1)[0]
                            for hit in secret_hits}
        for number, line in enumerate(text.splitlines(), start=1):
            private = outgoing_check.check_loaded_patterns(line, patterns)
            location = f"{path}:{number}"
            if (outgoing_check._check_local_paths(line)
                    or any(f.kind == "private-pattern" for f in private)
                    or location in secret_locations):
                hits.append(location)
        hits.extend(_email_hits(path))
    if failed or hits:
        print("memory-only commit: privacy check failed")
        for hit in hits:
            print(hit)
        return 1
    print(f"memory-only commit: privacy checks passed on {len(paths)} files")
    return 0


def main() -> int:
    try:
        return _check()
    except Exception:
        # Neither git stderr nor exception text is safe to disclose here.
        print("full suite: check unavailable")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
