# SPDX-License-Identifier: Apache-2.0
"""Windows' own programs, by full path."""

from __future__ import annotations

import ctypes
import sys
from pathlib import PureWindowsPath


def system_program(name: str) -> str:
    """The full path of a program in Windows' system folder.

    Starting one by bare name lets a file of that name in another folder be run
    instead. The folder is asked of Windows, not read from the environment.
    """
    if sys.platform != "win32":
        raise OSError("Windows programs exist only on Windows")
    buffer = ctypes.create_unicode_buffer(32768)
    length = ctypes.WinDLL("kernel32", use_last_error=True).GetSystemDirectoryW(buffer, len(buffer))
    if not 0 < length < len(buffer):
        raise OSError("Windows did not give its system folder")
    return str(PureWindowsPath(buffer.value) / name)
