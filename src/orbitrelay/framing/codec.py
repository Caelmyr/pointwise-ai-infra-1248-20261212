"""Ground receiver envelope. Separators and escapes can cross TCP chunks."""
from zlib import crc32

from .contracts import CRC, ESC, HEADER, MARK, MAX_PART, MAX_PARTS


def encode(channel, counter, tick, index, count, fragment):
    if not 1 <= len(fragment) <= MAX_PART or not 0 <= index < count <= MAX_PARTS:
        raise ValueError('fragment outside envelope limits')
    data = HEADER.pack(channel, counter, tick, index, count) + fragment
    return escape(data + CRC.pack(crc32(data)))


def escape(body):
    wire = bytearray([MARK])
    for value in body:
        if value in (MARK, ESC):
            wire.extend((ESC, value ^ 0x20))
        else:
            wire.append(value)
    wire.append(MARK)
    return bytes(wire)
