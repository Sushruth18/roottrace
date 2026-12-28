"""Frames of a Python traceback, as a JSON log line carries them in its `exception` field."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from app.codefix.sources import SourceFile

_FRAME = re.compile(
    r'^(?P<indent>[\s|+\-]*)File "(?P<path>[^"]+)", line (?P<line>\d+)(?:, in (?P<fn>.+))?$'
)
MAX_LINE_DIGITS = 7  # no source file is longer; int() refuses very long numbers
_CARETS = re.compile(r"^[\s|~^+\-]+$")


@dataclass(frozen=True)
class Frame:
    path: str
    line: int
    function: str
    code: str | None  # the source line the traceback printed, stripped


def parse_frames(exception: str) -> list[Frame]:
    """The frames, without those whose line number cannot be one (zero, absurdly long)."""
    lines = exception.splitlines()
    frames = []
    for i, text in enumerate(lines):
        match = _FRAME.match(text)
        if not match:
            continue
        digits = match.group("line")
        if len(digits) > MAX_LINE_DIGITS or int(digits) == 0:
            continue
        code = None
        if i + 1 < len(lines):
            following = lines[i + 1]
            indent = len(match.group("indent")) + (
                len(text) - len(text.lstrip()) - len(match.group("indent"))
            )
            deeper = len(following) - len(following.lstrip()) > indent
            if (
                deeper
                and following.strip()
                and not _FRAME.match(following)
                and not _CARETS.match(following)
            ):
                code = following.strip()
        frames.append(
            Frame(
                path=match.group("path"),
                line=int(digits),
                function=(match.group("fn") or "").strip(),
                code=code,
            )
        )
    return frames


def error_line(exception: str) -> str:
    """The last non-empty line: the exception type and message."""
    for text in reversed(exception.splitlines()):
        if text.strip():
            return text.strip()
    return ""


def path_matches(frame_path: str, suffix: str) -> bool:
    """The frame's path ends with the suffix, at a folder boundary."""
    frame_path = frame_path.replace("\\", "/")
    return frame_path == suffix or frame_path.endswith("/" + suffix)


def last_mapped_frame(
    exception: str,
    files: Sequence[SourceFile],
    line_exists: Callable[[str, int], bool] = lambda path, line: True,
) -> tuple[Frame, SourceFile] | None:
    """The last frame that lies in a mapped file, with that file. A frame whose line
    `line_exists` (given the mapped path and the number) denies is skipped."""
    for frame in reversed(parse_frames(exception)):
        for mapped in files:
            if path_matches(frame.path, mapped.runtime_suffix) and line_exists(
                mapped.path, frame.line
            ):
                return frame, mapped
    return None
