"""Guacamole protocol wire format.

An instruction is a list of elements, each encoded as ``LENGTH.VALUE`` and
separated by ``,``; the instruction ends with ``;``. LENGTH counts Unicode
code points, which matches Python's ``len()`` of a ``str``.

    4.size,1.0,4.1024,3.768;

The first element is the opcode. The empty opcode is reserved for messages
between the browser and the tunnel itself (for example ``ping``) and must not
be forwarded to guacd.
"""

from __future__ import annotations

from typing import Iterable, List, NamedTuple

INTERNAL_OPCODE = ""

# guacd limits element lengths far below this; anything longer is garbage.
_MAX_LENGTH_DIGITS = 7


class ProtocolError(ValueError):
    """Raised for data that is not a valid Guacamole instruction stream."""


class Instruction(NamedTuple):
    opcode: str
    args: List[str]
    raw: str


def encode(opcode: str, *args: object) -> str:
    """Encode one instruction."""
    elements = (str(value) for value in (opcode, *args))
    return ",".join(f"{len(value)}.{value}" for value in elements) + ";"


def _read_length(data: str, pos: int) -> tuple[int, int] | None:
    """Parse ``LENGTH.`` at ``pos``. Returns (length, value_start) or None if incomplete."""
    dot = data.find(".", pos, pos + _MAX_LENGTH_DIGITS + 1)
    if dot == -1:
        if len(data) - pos > _MAX_LENGTH_DIGITS:
            raise ProtocolError("element length is missing or too long")
        return None
    digits = data[pos:dot]
    if not digits or not (digits.isascii() and digits.isdigit()):
        raise ProtocolError(f"invalid element length {digits!r}")
    return int(digits), dot + 1


def complete_prefix_length(data: str) -> int:
    """Length of the longest prefix of ``data`` that consists of complete instructions."""
    pos = 0
    complete = 0
    size = len(data)
    while pos < size:
        parsed = _read_length(data, pos)
        if parsed is None:
            break
        length, start = parsed
        end = start + length
        if end >= size:
            break
        terminator = data[end]
        if terminator == ";":
            complete = end + 1
        elif terminator != ",":
            raise ProtocolError(f"unexpected element terminator {terminator!r}")
        pos = end + 1
    return complete


def parse(data: str) -> List[Instruction]:
    """Parse data that must consist of complete instructions only."""
    instructions: List[Instruction] = []
    elements: List[str] = []
    pos = 0
    start_of_instruction = 0
    size = len(data)
    while pos < size:
        parsed = _read_length(data, pos)
        if parsed is None:
            raise ProtocolError("incomplete instruction")
        length, start = parsed
        end = start + length
        if end >= size:
            raise ProtocolError("incomplete instruction")
        elements.append(data[start:end])
        terminator = data[end]
        if terminator == ";":
            raw = data[start_of_instruction : end + 1]
            instructions.append(Instruction(elements[0], elements[1:], raw))
            elements = []
            start_of_instruction = end + 1
        elif terminator != ",":
            raise ProtocolError(f"unexpected element terminator {terminator!r}")
        pos = end + 1
    if elements:
        raise ProtocolError("incomplete instruction")
    return instructions


class InstructionStream:
    """Splits an incrementally received character stream at instruction boundaries.

    The browser side handles partial instructions, but complete instructions per
    WebSocket message are cheaper to parse and are what Guacamole's own tunnel
    implementations send.
    """

    def __init__(self, max_pending: int = 1 << 20) -> None:
        self._pending = ""
        self._max_pending = max_pending

    def feed(self, data: str) -> str:
        """Add received data; return all instructions that are now complete."""
        buffer = self._pending + data if self._pending else data
        end = complete_prefix_length(buffer)
        self._pending = buffer[end:]
        if len(self._pending) > self._max_pending:
            raise ProtocolError("instruction exceeds the maximum size")
        return buffer[:end]

    @property
    def pending(self) -> str:
        return self._pending


def join(instructions: Iterable[Instruction]) -> str:
    return "".join(instruction.raw for instruction in instructions)
