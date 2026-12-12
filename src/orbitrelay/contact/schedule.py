"""Contact assignment and schedule lookup by satellite clock."""
from ..store import RelayError
from .contracts import Contact, Range


def contact_in(row):
    return Contact(row['name'], row['satellite'], row['primary_feed'], row['channel'],
                   Range(row['start'], row['stop']), Range(row['first_counter'], row['after_counter']))


def overlapping(database, satellite, window):
    rows = database.execute('''SELECT * FROM contact_plan WHERE satellite = ?
        AND start < ? AND stop > ? ORDER BY start, name''', (satellite, window.stop, window.start))
    return list(map(contact_in, rows))


def enforce_schedule(database, contact):
    for existing in overlapping(database, contact.satellite, contact.clock):
        if existing.channel == contact.channel:
            raise RelayError(f'channel is already assigned to {existing.name} in that interval', 409)


def scope(contact, receiver, tick, counter):
    if tick not in contact.clock:
        return 'outside-clock'
    if counter not in contact.counters:
        return 'outside-counter-window'
    if receiver != contact.channel:
        return 'other-virtual-channel'
    return None


def handovers(contacts, window):
    """Partition a clock by actual receivers expected to be listening."""
    edges = {window.start, window.stop}
    clipped = []
    for contact in contacts:
        intersection = contact.clock.intersection(window)
        clipped.append((contact, intersection))
        edges.update((intersection.start, intersection.stop))
    ordered = sorted(edges)
    result = []
    for start, stop in zip(ordered, ordered[1:]):
        active = sorted((item.channel, item.name, item.primary) for item, bounds in clipped if start in bounds)
        receivers = [{'channel': channel, 'pass': name, 'feed': feed} for channel, name, feed in active]
        result.append({**Range(start, stop).payload(), 'receivers': receivers})
    return result
