"""Adopted repairs, resumable delivery histories and renderer confirmation guards."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from urllib import request as urlrequest

from orbitrelay.console import dispatch, initialize
from orbitrelay.demonstration import pass_wire, schedule
from orbitrelay.framing.service import encode as frame
from orbitrelay.store import RelayError, open_db
from support import RelayCase

REPAIR_PAYLOAD = {'repair': 'fix-12', 'lane': 'control', 'feed': 'backup-rf', 'start': 12, 'stop': 13}


def db_rows(database):
    return {row['repair']: [ref['counter'] for ref in database.execute(
        'SELECT counter FROM repair_frames WHERE contact = ? AND repair = ? ORDER BY counter',
        ('perigee', row['repair']))]
        for row in database.execute('SELECT repair FROM repair_adoptions ORDER BY repair')}


class TestAdoption(RelayCase):
    def setUp(self):
        super().setUp()
        primary, backup = pass_wire()
        self.primary, self.backup = primary, backup
        self.receive(primary)
        self.op('open-lane', lane='control', start=100, stop=106)

    def feed_copy(self, *, chunked=False):
        if chunked:
            edge = self.backup.index(b'\x7d') + 1
            self.receive(self.backup[:edge], feed='backup-rf', offset=0)
            self.receive(self.backup[edge:], feed='backup-rf', offset=edge)
        else:
            self.receive(self.backup, feed='backup-rf')

    def adopt(self, **overrides):
        return self.op('apply-repair', **{**REPAIR_PAYLOAD, **overrides})

    def test_adoption_restores_deltas_with_original_feed_byte_spans(self):
        self.feed_copy()
        result = self.adopt()
        self.assertEqual(result['adopted_counters'], [12])
        adopted = result['reassembled_frames'][0]
        self.assertEqual(adopted['span'], {'feed': 'backup-rf', 'start': 2, 'stop': 24})
        timeline = self.op('timeline', start=100, stop=106)['events']
        self.assertEqual([item.get('position') for item in timeline], [1000, 1007, 1009, 2000, 1997, 2002])
        self.assertEqual(timeline[1]['frames'][1]['span']['feed'], 'backup-rf')
        packet = self.op('packets', start=101, stop=102)['packets'][0]
        self.assertEqual([item['span']['feed'] for item in packet['frames']],
                         ['live-rf', 'backup-rf', 'live-rf'])

    def test_identical_repair_request_replays_the_same_recorded_result(self):
        self.feed_copy()
        first = self.adopt()
        second = self.adopt()
        self.assertEqual(second, first)
        self.assertEqual(second['delivery']['epoch'], first['delivery']['epoch'])

    def test_reusing_repair_identifier_with_another_request_conflicts(self):
        self.feed_copy()
        self.adopt()
        with self.assertRaisesRegex(RelayError, 'already committed'):
            self.adopt(start=11, stop=13)

    def test_unverified_repair_cannot_be_adopted(self):
        self.receive(frame(3, 12, 102, 1, 3, b'zz'), feed='backup-rf')
        with self.assertRaisesRegex(RelayError, 'no candidate frame was verified'):
            self.adopt()
        self.assertEqual(self.op('timeline', start=101, stop=102)['events'][0]['type'], 'gap')

    def test_adoption_after_cursor_crossed_resets_history_to_supporting_anchor(self):
        self.feed_copy()
        offered = self.op('take', lane='control', limit=4)
        self.ack(offered, lane='control')
        result = self.adopt()
        delivery = result['delivery']
        self.assertEqual(delivery['strategy'], 'reset-history')
        self.assertEqual(delivery['resume_start'], 100)
        self.assertEqual(delivery['replayed_intervals'], [{'start': 101, 'stop': 103}])
        self.assertEqual(delivery['applied_cursor_before_reset'], 104)
        self.assertEqual((delivery['epoch'], delivery['resume_stop']), (2, 106))
        replay = self.op('take', lane='control', limit=6)
        self.assertEqual(replay['epoch'], 2)
        self.assertEqual([item.get('position') for item in replay['events']],
                         [1000, 1007, 1009, 2000, 1997, 2002])
        receipt = self.ack(replay, lane='control')
        self.assertEqual(receipt['next'], 106)
        # The original applied page and its receipt remain queryable.
        old = self.op('delivered', lane='control', batch=offered['batch'])
        self.assertEqual(old['receipt']['epoch'], 1)
        pages = self.op('rendered', lane='control')['pages']
        self.assertEqual([page['receipt']['epoch'] for page in pages], [1, 2])

    def test_successful_receipt_retry_after_reset_reads_back_without_advancing(self):
        self.feed_copy()
        applied = self.op('take', lane='control', limit=4)
        self.ack(applied, lane='control')
        self.adopt()
        self.assertEqual(self.op('lane', lane='control')['next'], 100)
        # Replaying the original successful ack reads the original receipt and never moves the new cursor.
        receipt = self.op('delivered', lane='control', batch=applied['batch'])['receipt']
        self.assertEqual(self.op('ack', lane='control', batch=applied['batch'], through=104), receipt)
        self.assertEqual(self.op('lane', lane='control')['next'], 100)

    def test_repair_inside_unapplied_suffix_keeps_the_current_history(self):
        self.feed_copy()
        first = self.op('take', lane='control', limit=1)
        self.ack(first, lane='control')
        result = self.adopt()
        self.assertEqual(result['delivery']['strategy'], 'append-suffix')
        self.assertEqual(result['delivery']['epoch'], 1)
        self.assertEqual(result['delivery']['resume_start'], 101)
        repaired = self.op('take', lane='control', limit=5)
        self.assertEqual(repaired['epoch'], 1)
        self.assertEqual([item.get('position') for item in repaired['events']],
                         [1007, 1009, 2000, 1997, 2002])
        receipt = self.ack(repaired, lane='control')
        self.assertEqual((receipt['next'], receipt['epoch']), (106, 1))

    def test_unconfirmed_page_with_rewritten_evidence_is_quarantined(self):
        self.feed_copy()
        pending = self.op('take', lane='control', limit=4)
        result = self.adopt()
        self.assertEqual([item['batch'] for item in result['delivery']['invalidated_batches']],
                         [pending['batch']])
        with self.assertRaisesRegex(RelayError, 'superseded by an adopted repair'):
            self.ack(pending, lane='control')
        delivered = self.op('delivered', lane='control', batch=pending['batch'])
        self.assertTrue(delivered['stale'])
        fresh = self.op('take', lane='control', limit=6)
        self.assertEqual(fresh['events'][1]['position'], 1007)

    def test_adopted_evidence_participates_in_later_repair_checks(self):
        self.feed_copy()
        self.adopt()
        report = self.op('repair-check', feed='backup-rf', start=12, stop=13)
        self.assertEqual(report['verified_counters'], [])
        self.assertEqual(report['decisions'][0]['verdict'], 'duplicate')
        self.assertEqual(self.op('gaps')['missing_counter_ranges'], [])

    def test_chunked_ingest_and_repeated_adoption_are_consistent(self):
        self.feed_copy(chunked=True)
        first = self.adopt()
        self.assertEqual(first['adopted_counters'], [12])
        again = self.adopt()
        self.assertEqual(again, first)
        intervals = self.op('coverage')['intervals']
        self.assertEqual([(item['kind'], item['anchor']) for item in intervals],
                         [('point', 100), ('point', 103)])


class TestMultiRepair(RelayCase):
    def setUp(self):
        super().setUp()  # registers the contact but receives no frames

    def test_partial_packet_fill_is_refused_then_complete_repair_accumulates(self):
        pieces = [b'A\x00', b'\x00', b'\x00', b'\x0cOK']
        primary = frame(3, 10, 100, 0, 4, pieces[0]) + frame(3, 13, 100, 3, 4, pieces[3])
        self.receive(primary)
        first_copy = frame(3, 11, 100, 1, 4, pieces[1])
        second_copy = frame(3, 12, 100, 2, 4, pieces[2])
        self.receive(first_copy + second_copy, feed='backup-rf')
        self.op('open-lane', lane='control', start=100, stop=106)
        with self.assertRaisesRegex(RelayError, 'no candidate frame was verified'):
            self.op('apply-repair', repair='multi', lane='control', feed='backup-rf',
                    start=11, stop=12)
        full = self.op('apply-repair', repair='multi', lane='control', feed='backup-rf',
                       start=11, stop=13)
        self.assertEqual(full['adopted_counters'], [11, 12])
        point = self.op('timeline', start=100, stop=101)['events'][0]
        self.assertEqual((point['position'], point['label']), (12, 'OK'))
        self.assertEqual([item['span']['feed'] for item in point['frames']],
                         ['live-rf', 'backup-rf', 'backup-rf', 'live-rf'])
        self.assertEqual(db_rows(self.db), {'multi': [11, 12]})

    def test_independent_repairs_accumulate_into_one_operative_trajectory(self):
        from orbitrelay.packets.service import encode as packet

        # Two independent anchor packets, each split over three frames with a bounded middle hole.
        first = packet('A', 1000, 'alpha')
        second = packet('A', 2000, 'beta')
        primary = (frame(3, 10, 100, 0, 3, first[:5]) + frame(3, 12, 100, 2, 3, first[7:])
                   + frame(3, 13, 103, 0, 3, second[:4]) + frame(3, 15, 103, 2, 3, second[6:]))
        self.receive(primary)
        self.op('open-lane', lane='control', start=100, stop=106)
        fill_first = frame(3, 11, 100, 1, 3, first[5:7])
        fill_second = frame(3, 14, 103, 1, 3, second[4:6])
        self.receive(fill_first, feed='backup-one')
        self.receive(fill_second, feed='backup-two')
        first_adoption = self.op('apply-repair', repair='fill-11', lane='control',
                                 feed='backup-one', start=11, stop=12)
        self.assertEqual(first_adoption['adopted_counters'], [11])
        second_adoption = self.op('apply-repair', repair='fill-14', lane='control',
                                  feed='backup-two', start=14, stop=15)
        self.assertEqual(second_adoption['adopted_counters'], [14])
        timeline = self.op('timeline', start=100, stop=104)['events']
        self.assertEqual([(event['tick'], event.get('position')) for event in timeline],
                         [(100, 1000), (101, None), (102, None), (103, 2000)])
        self.assertEqual(sorted(db_rows(self.db)), ['fill-11', 'fill-14'])
        restored = {event['tick']: [part['span']['feed'] for part in event['frames']]
                    for event in timeline if event['type'] == 'point'}
        self.assertEqual(restored[100], ['live-rf', 'backup-one', 'live-rf'])
        self.assertEqual(restored[103], ['live-rf', 'backup-two', 'live-rf'])


class TestAdoptionPersistence(RelayCase):
    def _run(self, database_path, payload):
        command = [sys.executable, '-m', 'orbitrelay', '--db', str(database_path), 'demo']
        subprocess.run(command, check=True, cwd=Path(__file__).parents[1],
                       env={'PYTHONPATH': str(Path(__file__).parents[1] / 'src'), 'PATH': os.environ['PATH']})
        root = Path(__file__).parents[1]
        for example in ('examples/copy-head.json', 'examples/copy-tail.json'):
            subprocess.run([sys.executable, '-m', 'orbitrelay', '--db', str(database_path),
                            'append', str(root / example)], check=True,
                           cwd=root, env={'PYTHONPATH': str(root / 'src'), 'PATH': os.environ['PATH']})

    def test_full_scenario_survives_process_restarts(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'perigee.sqlite'
            self._run(path, None)
            root = Path(__file__).parents[1]
            env = {'PYTHONPATH': str(root / 'src'), 'PATH': os.environ['PATH']}

            def cli(command, payload):
                raw = json.dumps(payload).encode()
                done = subprocess.run([sys.executable, '-m', 'orbitrelay', '--db', str(path), command, '-'],
                                      input=raw, cwd=root, env=env, check=True, capture_output=True)
                return json.loads(done.stdout)

            check = cli('repair-check', {'pass': 'perigee', 'feed': 'backup-rf', 'start': 12, 'stop': 13})
            self.assertEqual(check['verified_counters'], [12])
            adoption = cli('apply-repair', {'pass': 'perigee', **REPAIR_PAYLOAD})
            self.assertEqual(adoption['delivery']['strategy'], 'reset-history')
            replay = cli('take', {'pass': 'perigee', 'lane': 'control', 'limit': 6})
            self.assertEqual([item.get('position') for item in replay['events']],
                             [1000, 1007, 1009, 2000, 1997, 2002])
            receipt = cli('ack', {'pass': 'perigee', 'lane': 'control',
                                  'batch': replay['batch'], 'through': replay['stop']})
            self.assertEqual(receipt['next'], 106)
            # Retrying the exact adoption in another process reads back the same committed result.
            repeated = cli('apply-repair', {'pass': 'perigee', **REPAIR_PAYLOAD})
            self.assertEqual(repeated['delivery'], adoption['delivery'])
            lane = cli('lane', {'pass': 'perigee', 'lane': 'control'})
            self.assertTrue(lane['finished'])

    def test_suffix_scenario_restarts_and_serves_the_same_history(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'perigee.sqlite'
            root = Path(__file__).parents[1]
            env = {'PYTHONPATH': str(root / 'src'), 'PATH': os.environ['PATH']}
            with open_db(path) as database:
                initialize(database)
                dispatch(database, 'register', schedule())
                primary, backup = pass_wire()
                dispatch(database, 'append', {'pass': 'perigee', 'feed': 'live-rf',
                                              'offset': 0, 'hex': primary.hex()})
                dispatch(database, 'open-lane', {'pass': 'perigee', 'lane': 'control',
                                                 'start': 100, 'stop': 106})
                page = dispatch(database, 'take', {'pass': 'perigee', 'lane': 'control', 'limit': 1})
                dispatch(database, 'ack', {'pass': 'perigee', 'lane': 'control',
                                           'batch': page['batch'], 'through': page['stop']})
                dispatch(database, 'append', {'pass': 'perigee', 'feed': 'backup-rf',
                                              'offset': 0, 'hex': backup.hex()})

            def cli(command, payload):
                done = subprocess.run([sys.executable, '-m', 'orbitrelay', '--db', str(path), command, '-'],
                                      input=json.dumps(payload).encode(), cwd=root, env=env,
                                      check=True, capture_output=True)
                return json.loads(done.stdout)

            adoption = cli('apply-repair', {'pass': 'perigee', **REPAIR_PAYLOAD})
            self.assertEqual(adoption['delivery']['strategy'], 'append-suffix')
            self.assertEqual(adoption['delivery']['epoch'], 1)
            reopened = cli('lane', {'pass': 'perigee', 'lane': 'control'})
            self.assertEqual((reopened['next'], reopened['epoch']), (101, 1))


class TestAdoptionHttp(RelayCase):
    def test_apply_repair_is_served_over_http(self):
        from orbitrelay.endpoint import serve

        primary, backup = pass_wire()
        self.receive(primary)
        self.receive(backup, feed='backup-rf')
        self.op('open-lane', lane='control', start=100, stop=106)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'http.sqlite'
            with open_db(path) as database:
                initialize(database)
                dispatch(database, 'register', schedule())
                dispatch(database, 'append', {'pass': 'perigee', 'feed': 'live-rf',
                                              'offset': 0, 'hex': primary.hex()})
                dispatch(database, 'append', {'pass': 'perigee', 'feed': 'backup-rf',
                                              'offset': 0, 'hex': backup.hex()})
                dispatch(database, 'open-lane', {'pass': 'perigee', 'lane': 'control',
                                                 'start': 100, 'stop': 106})
            server = serve(path, '127.0.0.1', 0)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                port = server.server_address[1]
                http = urlrequest.Request(f'http://127.0.0.1:{port}/v1/apply-repair',
                                          data=json.dumps({'pass': 'perigee', **REPAIR_PAYLOAD}).encode(),
                                          headers={'Content-Type': 'application/json'})
                with urlrequest.urlopen(http) as response:
                    result = json.loads(response.read())
                self.assertEqual(result['adopted_counters'], [12])
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)
