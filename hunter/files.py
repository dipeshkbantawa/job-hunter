"""Reading and replacing small data files on Windows, where antivirus or another reader can lock one for a moment."""
import os
import time
from pathlib import Path

WAITS = (0.05, 0.1, 0.2, 0.4, 0.8, 1.6)


def _patiently(step):
    for wait in WAITS:
        try:
            return step()
        except PermissionError:
            time.sleep(wait)
    return step()


def read_text(path: Path) -> str:
    return _patiently(lambda: Path(path).read_text(encoding="utf-8"))


def replace(temp: Path, path: Path) -> None:
    """Put the finished temporary file in place. The old file stays whole until then."""
    _patiently(lambda: os.replace(temp, path))
