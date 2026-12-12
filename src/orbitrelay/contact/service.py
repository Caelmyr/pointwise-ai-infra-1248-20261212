"""Manage downlink schedules and provide a clock-based handoff view."""
from ..store import RelayError
from .contracts import Contact, Range, identifier
from .schedule import contact_in, enforce_schedule, overlapping, scope


def install(database):
    database.execute('''CREATE TABLE IF NOT EXISTS contact_plan (
        name TEXT PRIMARY KEY, satellite TEXT NOT NULL, primary_feed TEXT NOT NULL,
        channel INTEGER NOT NULL, start INTEGER NOT NULL, stop INTEGER NOT NULL,
        first_counter INTEGER NOT NULL, after_counter INTEGER NOT NULL
    ) WITHOUT ROWID''')
    database.execute('''CREATE INDEX IF NOT EXISTS contacts_by_clock
        ON contact_plan (satellite, start, stop)''')


def register(database, data):
    entry = Contact.parse(data)
    old = database.execute('SELECT * FROM contact_plan WHERE name = ?', (entry.name,)).fetchone()
    if old is not None:
        if contact_in(old) != entry:
            raise RelayError('contact ID already reserves another plan', 409)
        return entry.payload()
    enforce_schedule(database, entry)
    database.execute('INSERT INTO contact_plan VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                     (entry.name, entry.satellite, entry.primary, entry.channel, entry.clock.start,
                      entry.clock.stop, entry.counters.start, entry.counters.stop))
    return entry.payload()


def fetch(database, name):
    name = identifier(name, 'pass')
    row = database.execute('SELECT * FROM contact_plan WHERE name = ?', (name,)).fetchone()
    if row is None:
        raise RelayError(f'no planned contact {name}', 404)
    return contact_in(row)


def schedule(database, data):
    satellite = identifier(data.get('satellite'), 'satellite')
    window = Range.parse(data)
    contacts = overlapping(database, satellite, window)
    return {'satellite': satellite, **window.payload(), 'contacts': [
        {**entry.payload(), 'intersection': entry.clock.intersection(window).payload()} for entry in contacts]}


def inspect_frame(contact, frame):
    return scope(contact, frame.channel, frame.tick, frame.counter)


def receiver_plan(database, data):
    from .schedule import handovers

    window = Range.parse(data)
    satellite = identifier(data.get('satellite'), 'satellite')
    contacts = overlapping(database, satellite, window)
    transfers = handovers(contacts, window)
    for segment in transfers:
        segment['ticks'] = segment['stop'] - segment['start']
    return {'satellite': satellite, **window.payload(), 'segments': transfers,
            'unobserved_ticks': sum(item['stop'] - item['start'] for item in transfers if not item['receivers'])}
