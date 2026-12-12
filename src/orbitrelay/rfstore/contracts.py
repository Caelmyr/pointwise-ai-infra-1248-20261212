"""Append requests carry the sender's absolute feed offset."""
from dataclasses import dataclass
import re

from ..contact.contracts import identifier, number, Range
from ..store import RelayError

MAX_CHUNK = 256 * 1024
MAX_OFFSET = 2**63 - 1


@dataclass(frozen=True)
class Append:
    feed: str
    offset: int
    data: bytes

    @classmethod
    def parse(cls, payload):
        source = identifier(payload.get('feed'), 'feed')
        offset = number(payload.get('offset'), 'offset', upper=MAX_OFFSET)
        text = payload.get('hex')
        if not isinstance(text, str) or not 2 <= len(text) <= 2 * MAX_CHUNK:
            raise RelayError('hex must encode 1 to 262144 bytes')
        if len(text) % 2 or not re.fullmatch(r'[0-9a-fA-F]+', text):
            raise RelayError('invalid received bytes')
        data = bytes.fromhex(text)
        if offset + len(data) > MAX_OFFSET:
            raise RelayError('received bytes exceed the offset limit')
        return cls(source, offset, data)


@dataclass(frozen=True)
class FeedWindow:
    name: str
    interval: Range

    @classmethod
    def parse(cls, data):
        lower = number(data.get('start'), 'start', upper=MAX_OFFSET)
        upper = number(data.get('stop'), 'stop', upper=MAX_OFFSET)
        if not 0 < upper - lower <= MAX_CHUNK:
            raise RelayError('requested bytes must form a bounded nonempty interval')
        return cls(identifier(data.get('feed'), 'feed'), Range(lower, upper))
