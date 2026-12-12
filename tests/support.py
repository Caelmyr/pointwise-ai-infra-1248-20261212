"""Receiver and renderer harness using the same dispatcher as normal clients."""
import unittest

from orbitrelay.console import dispatch, initialize
from orbitrelay.demonstration import pass_wire, schedule
from orbitrelay.store import open_db


class RelayCase(unittest.TestCase):
    def setUp(self):
        connection = open_db(':memory:')
        self.db = connection.__enter__()
        self.addCleanup(connection.__exit__, None, None, None)
        initialize(self.db)
        self.op('register', **schedule())

    def op(self, operation, **payload):
        return dispatch(self.db, operation, {'pass': 'perigee', **payload})

    def receive(self, wire, *, feed='live-rf', offset=0):
        return self.op('append', feed=feed, offset=offset, hex=wire.hex())

    def seed(self, backup=False):
        primary, repair = pass_wire()
        self.receive(primary)
        if backup:
            self.receive(repair, feed='backup-rf')

    def lane(self, name='main', *, start=100, stop=106):
        return self.op('open-lane', lane=name, start=start, stop=stop)

    def ack(self, item, *, lane=None, through=None):
        return self.op('ack', lane=lane or item['lane'], batch=item['batch'],
                       through=item['stop'] if through is None else through)
