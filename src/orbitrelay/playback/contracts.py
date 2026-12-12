"""Replay contracts separate delivered proposals from acknowledged application."""
from dataclasses import dataclass
import hashlib
import json

from ..contact.contracts import identifier, number, Range
from ..store import RelayError

MAX_PAGE = 256


def lane_id(payload):
    return identifier(payload.get('lane'), 'lane')


def batch_id(value):
    if not isinstance(value, str) or len(value) != 64 or any(c not in '0123456789abcdef' for c in value):
        raise RelayError('batch must be a lowercase SHA-256 identifier')
    return value


def requested_length(payload):
    return number(payload.get('limit', 16), 'limit', 1, MAX_PAGE)


@dataclass(frozen=True)
class Cursor:
    contact: str
    lane: str
    clock: Range
    at: int
    epoch: int

    def payload(self):
        return {'pass': self.contact, 'lane': self.lane, **self.clock.payload(),
                'next': self.at, 'epoch': self.epoch, 'finished': self.at == self.clock.stop}


def encoded(payload):
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def batch_digest(contact, lane, epoch, page):
    return hashlib.sha256(encoded([contact, lane, epoch, page]).encode()).hexdigest()
