"""Write an artefact so that an existing complete file is never damaged."""
from __future__ import annotations

import contextlib
import errno
import os
from collections.abc import Iterator
from pathlib import Path
from typing import TextIO


@contextlib.contextmanager
def open_for_replace(filepath: str | Path) -> Iterator[TextIO]:
    """Open a temporary file that replaces ``filepath`` once it is written and closed.

    If anything fails before that, the temporary file is removed and an existing
    ``filepath`` keeps its content.

    Raises:
        OSError: If the file cannot be written, or if ``filepath`` is read-only.
    """
    target = Path(filepath)
    # Read-only marks a finished recording. os.replace() respects that on Windows only.
    if target.exists() and not os.access(target, os.W_OK):
        raise PermissionError(errno.EACCES, "File is read-only", str(target))

    temporary = target.with_name(target.name + ".tmp")
    try:
        with temporary.open("w", newline="", encoding="utf-8") as fh:
            yield fh
        os.replace(temporary, target)
    except BaseException:
        with contextlib.suppress(OSError):
            temporary.unlink()
        raise
