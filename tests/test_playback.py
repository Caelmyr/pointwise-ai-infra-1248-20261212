from pathlib import Path
from tempfile import TemporaryDirectory

from orbitrelay.console import dispatch
from orbitrelay.demonstration import demo
from orbitrelay.store import open_db, RelayError
from support import RelayCase


class TestPlayback(RelayCase):
    def setUp(self):
        super().setUp()
        self.seed()
        self.lane()

    def test_offer_does_not_count_as_applied_until_confirmed(self):
        proposed = self.op('take', lane='main', limit=4)
        self.assertEqual(self.op('lane', lane='main')['next'], 100)
        self.assertEqual(self.op('rendered', lane='main')['pages'], [])
        receipt = self.ack(proposed)
        self.assertEqual(receipt['next'], 104)
        self.assertEqual(self.op('rendered', lane='main')['pages'][0]['receipt'], receipt)

    def test_same_batch_retry_preserves_original_consumption(self):
        proposed = self.op('take', lane='main', limit=4)
        saved = self.ack(proposed)
        second = self.op('take', lane='main', limit=2)
        self.ack(second)
        self.assertEqual(self.ack(proposed), saved)
        self.assertEqual(self.op('lane', lane='main')['next'], 106)
        self.assertTrue(self.op('take', lane='main')['finished'])

    def test_different_lanes_cannot_reuse_the_same_acknowledgment(self):
        proposed = self.op('take', lane='main', limit=3)
        self.lane('preview')
        alternate = self.op('take', lane='preview', limit=3)
        self.assertNotEqual(alternate['batch'], proposed['batch'])
        with self.assertRaisesRegex(RelayError, 'not delivered'):
            self.ack(proposed, lane='preview')
        self.assertEqual(self.op('lane', lane='preview')['next'], 100)

    def test_tail_cannot_acknowledge_an_unoffered_end(self):
        offered = self.op('take', lane='main', limit=3)
        with self.assertRaisesRegex(RelayError, 'does not match'):
            self.ack(offered, through=102)
        self.assertEqual(self.op('lane', lane='main')['next'], 100)

    def test_seek_requires_independent_anchor_and_advances_epoch(self):
        with self.assertRaisesRegex(RelayError, 'independent anchor'):
            self.op('seek', lane='main', tick=104)
        located = self.op('seek', lane='main', tick=103)
        self.assertEqual((located['epoch'], located['next']), (2, 103))
        self.assertEqual(self.op('take', lane='main', limit=2)['events'][1]['position'], 1997)

    def test_a_second_incomplete_offer_cannot_skip_already_applied_ticks(self):
        short = self.op('take', lane='main', limit=1)
        longer = self.op('take', lane='main', limit=2)
        self.ack(short)
        with self.assertRaisesRegex(RelayError, 'cross the rendering cursor'):
            self.ack(longer)

    def test_committed_page_is_readable_after_real_database_reopen(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'replay.sqlite'
            expected = demo(path)['applied']
            with open_db(path) as database:
                data = dispatch(database, 'rendered', {'pass': 'perigee', 'lane': 'control'})
                self.assertEqual(data['pages'][0]['receipt'], expected)
                event_types = [item['type'] for item in data['pages'][0]['page']['events']]
                self.assertEqual(event_types, ['point', 'gap', 'gap', 'point'])

    def test_history_is_paginated_in_actual_application_order(self):
        for _ in range(3):
            self.ack(self.op('take', lane='main', limit=2))
        first = self.op('rendered', lane='main', limit=2)
        second = self.op('rendered', lane='main', limit=2, after=first['after'])
        self.assertEqual([p['receipt']['stop'] for p in first['pages']], [102, 104])
        self.assertEqual([p['receipt']['stop'] for p in second['pages']], [106])
        self.assertIsNone(second['after'])

    def test_offer_keeps_original_bytes_after_a_new_epoch_starts(self):
        old = self.op('take', lane='main', limit=3)
        self.op('seek', lane='main', tick=100)
        report = self.op('delivered', lane='main', batch=old['batch'])
        self.assertEqual((report['offered_epoch'], report['current_epoch']), (1, 2))
        self.assertEqual(report['page']['events'], old['events'])

    def test_previous_receipt_retry_after_explicit_seek_does_not_apply_it_again(self):
        one = self.op('take', lane='main', limit=2)
        original = self.ack(one)
        rewound = self.op('seek', lane='main', tick=100)
        self.assertEqual(rewound['next'], 100)
        self.assertEqual(self.ack(one), original)
        self.assertEqual(self.op('lane', lane='main')['next'], 100)
        now = self.op('take', lane='main', limit=2)
        self.assertEqual(now['events'], one['events'])
        self.assertNotEqual(now['batch'], one['batch'])
        self.assertEqual(self.ack(now)['epoch'], rewound['epoch'])
        records = self.op('rendered', lane='main')['pages']
        self.assertEqual([record['receipt']['epoch'] for record in records], [1, 2])

    def test_lane_window_is_stable_and_stops_before_full_contact(self):
        left = self.lane('analysis', start=103, stop=105)
        self.assertEqual(left['next'], 103)
        page = self.op('take', lane='analysis', limit=100)
        self.assertEqual([item['tick'] for item in page['events']], [103, 104])
        self.assertEqual(self.ack(page)['next'], 105)
        self.assertTrue(self.op('lane', lane='analysis')['finished'])
        with self.assertRaisesRegex(RelayError, 'different scheduled range'):
            self.lane('analysis', start=103, stop=106)
