"""An orbit point declares its exact chain of input packet ticks."""
from dataclasses import dataclass

from ..contact.contracts import Range


@dataclass(frozen=True)
class OrbitPoint:
    tick: int
    position: int
    anchor: int
    packet: object

    def payload(self):
        return {'type': 'point', 'tick': self.tick, 'position': self.position, 'label': self.packet.label,
                'dependency': Range(self.anchor, self.tick + 1).payload(),
                'frames': [frame.payload() for frame in self.packet.frames]}


@dataclass(frozen=True)
class OrbitGap:
    tick: int
    reason: str
    counters: tuple[int, ...] = ()

    def payload(self):
        return {'type': 'gap', 'tick': self.tick, 'reason': self.reason, 'counters': list(self.counters)}


@dataclass(frozen=True)
class Trajectory:
    lane: tuple[OrbitPoint | OrbitGap, ...]
    clock: Range

    def at(self, tick):
        return self.lane[tick - self.clock.start] if tick in self.clock else None

    def interval(self, window):
        return self.lane[window.start - self.clock.start:window.stop - self.clock.start]

    def anchor_before(self, tick):
        item = self.at(tick)
        if isinstance(item, OrbitPoint):
            return item.anchor
        prior = self.lane[:min(tick, self.clock.stop) - self.clock.start]
        return next((point.anchor for point in reversed(prior) if isinstance(point, OrbitPoint)), None)


def reason_for_change(before, after):
    if isinstance(after, OrbitGap):
        return 'evidence-withdrawn' if isinstance(before, OrbitPoint) else 'gap-evidence-updated'
    if isinstance(before, OrbitGap):
        return 'point-restored'
    if before.position != after.position:
        return 'position-revised'
    return 'provenance-revised'
