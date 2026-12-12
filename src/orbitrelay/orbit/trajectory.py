"""Predictive samples depend on a consecutive in-order run from an absolute fix."""
from .contracts import OrbitGap, OrbitPoint, Trajectory


def solve(clock, packet_view):
    events = []
    previous = position = anchor = None
    for tick in range(clock.start, clock.stop):
        packet = packet_view.packets.get(tick)
        if packet is None:
            fault = packet_view.faults.get(tick)
            reason = fault.reason if fault else 'no-packet'
            events.append(OrbitGap(tick, reason, fault.counters if fault else ()))
            previous = position = anchor = None
        elif packet.anchor:
            previous = packet
            position = packet.scalar
            anchor = tick
            events.append(OrbitPoint(tick, position, anchor, packet))
        elif previous is None or previous.after_counter != packet.start_counter:
            events.append(OrbitGap(tick, 'unproven-delta-predecessor'))
            previous = position = anchor = None
        else:
            previous = packet
            position += packet.scalar
            events.append(OrbitPoint(tick, position, anchor, packet))
    return Trajectory(tuple(events), clock)
