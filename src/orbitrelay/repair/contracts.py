"""A copy can provide bytes for a sequence window observed missing in the main feed."""
from dataclasses import dataclass

from ..contact.contracts import identifier, Range
from ..store import RelayError


@dataclass(frozen=True)
class RepairRequest:
    feed: str
    requested: Range

    @classmethod
    def parse(cls, contact, data):
        source = identifier(data.get('feed'), 'feed')
        if source == contact.primary:
            raise RelayError('repair feed must be separate from the primary receiver')
        requested = Range.parse(data)
        if requested.intersection(contact.counters) != requested:
            raise RelayError('repair sequence range exceeds the contact')
        return cls(source, requested)


@dataclass(frozen=True)
class RepairStatus:
    frame: object
    verdict: str

    def payload(self):
        return {'verdict': self.verdict, **self.frame.payload()}


@dataclass(frozen=True)
class RepairAnalysis:
    request: RepairRequest
    timeline: object
    original: object
    changes: tuple[Range, ...]
    decisions: tuple[RepairStatus, ...]

    def evidence(self):
        return [item.payload() for item in self.decisions]

    def accepted(self):
        return [item.frame.counter for item in self.decisions if item.verdict == 'verified']
