"""Report both decoded packets and sequence evidence still under quarantine."""
from dataclasses import dataclass

from ..contact.contracts import Range
from ..rfstore.service import catalog
from .assembly import assemble, coordinates, group_by_tick, unique_by_counter
from .contracts import Packet, PacketFault, encode


@dataclass(frozen=True)
class PacketView:
    frames: dict
    packets: dict
    faults: dict
    conflicts: frozenset[int]

    def payload(self, window):
        return {'packets': [packet.payload() for tick, packet in sorted(self.packets.items()) if tick in window],
                'faults': [fault.payload() for tick, fault in sorted(self.faults.items()) if tick in window],
                'conflicts': sorted(self.conflicts)}


def reconstruct(frames, ignored=()):
    selected, conflicts = unique_by_counter(frames)
    conflicts.update(ignored)
    for sequence in conflicts:
        selected.pop(sequence, None)
    packets = {}
    faults = {}
    for tick, group in group_by_tick(selected.values()).items():
        result = assemble(tick, group)
        if isinstance(result, Packet):
            packets[tick] = result
        else:
            faults[tick] = result
    return PacketView(selected, packets, faults, frozenset(conflicts))


def primary(database, contact):
    return reconstruct(catalog(database, contact.name, contact.primary))


def effective(database, contact):
    """Primary evidence plus backup frames committed through adopted repairs.

    Adopted frames keep their original feed coordinates, so reassembled packets
    still carry the real pre-unescape byte spans of both receivers.
    """
    from ..repair.adoption import adopted_frame_refs
    from ..rfstore.receiver import frame_in

    frames = catalog(database, contact.name, contact.primary)
    for reference in adopted_frame_refs(database, contact.name):
        row = database.execute('SELECT * FROM received_frames WHERE contact = ? AND feed = ? AND rstart = ?',
                               (contact.name, reference['feed'], reference['rstart'])).fetchone()
        frames.append(frame_in(row))
    return reconstruct(frames)


def fragment_holes(view):
    """Recover only bounded holes whose two sides certify the same packet."""
    holes = {}
    for tick, group in group_by_tick(view.frames.values()).items():
        location = coordinates(group)
        if location is None:
            continue
        first, count = location
        present = {frame.counter for frame in group}
        for index in range(1, count - 1):
            missing = first + index
            if (min(present) < missing < max(present) and missing not in view.frames
                    and missing not in view.conflicts):
                guess = (tick, index, count)
                holes[missing] = guess if missing not in holes else None
    return {sequence: expected for sequence, expected in holes.items() if expected is not None}


def counter_windows(frames, window):
    result = []
    pointer = window.start
    for pos in sorted(frames):
        if pos not in window:
            continue
        if pos > pointer:
            result.append(Range(pointer, pos).payload())
        pointer = pos + 1
    if pointer < window.stop:
        result.append(Range(pointer, window.stop).payload())
    return result
