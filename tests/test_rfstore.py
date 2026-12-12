from pathlib import Path
from tempfile import TemporaryDirectory

from orbitrelay.console import dispatch, initialize
from orbitrelay.demonstration import pass_wire, schedule
from orbitrelay.framing.service import encode
from orbitrelay.store import open_db, RelayError
from support import RelayCase


class TestRFStore(RelayCase):
    def test_repeat_identical_chunk_is_idempotent(self):
        raw = encode(3, 10, 100, 0, 1, b'hello')
        self.assertEqual(self.receive(raw)['accepted'], 1)
        self.assertTrue(self.receive(raw)['replayed'])
        self.assertEqual(len(self.op('frames')), 1)

    def test_wrong_retry_or_gap_never_changes_offset(self):
        self.receive(b'abc')
        with self.assertRaisesRegex(RelayError, 'differs'):
            self.receive(b'zzz')
        with self.assertRaisesRegex(RelayError, 'cursor is 3'):
            self.receive(b'zzz', offset=4)
        self.assertEqual(self.op('feed', feed='live-rf')['next_offset'], 3)

    def test_wire_range_can_cross_multiple_appends(self):
        raw = encode(3, 10, 100, 0, 1, 'abc~日'.encode())
        self.receive(raw[:11])
        self.receive(raw[11:], offset=11)
        result = self.op('raw', feed='live-rf', start=8, stop=15)
        self.assertEqual(bytes.fromhex(result['hex']), raw[8:15])
        check = self.op('verify-frame', feed='live-rf', start=0)
        self.assertTrue(check['verified'])
        self.assertEqual(check['span']['stop'], len(raw))

    def test_out_of_plan_frame_produces_a_diagnostic_with_original_offsets(self):
        first = encode(5, 10, 100, 0, 1, b'same-tick')
        second = encode(3, 10, 100, 0, 1, b'correct')
        result = self.receive(first + second)
        self.assertEqual((result['accepted'], result['faults']), (1, 1))
        faults = self.op('feed', feed='live-rf')['faults']
        self.assertEqual(faults, [dict(start=0, stop=len(first), reason='other-virtual-channel')])
        self.assertEqual(self.op('frames')[0]['span']['start'], len(first))

    def test_close_records_partial_frame_only_once(self):
        self.receive(b'\x7e\x01')
        state = self.op('seal-feed', feed='live-rf')
        self.assertTrue(state['closed'])
        self.assertEqual(state['faults'][0]['reason'], 'truncated-frame')
        self.assertEqual(self.op('seal-feed', feed='live-rf'), state)
        with self.assertRaisesRegex(RelayError, 'cannot append'):
            self.receive(b'\x7e', offset=2)

    def test_escape_checkpoint_survives_receiver_restart(self):
        _, repair = pass_wire()
        edge = repair.index(b'\x7d') + 1
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'rx.sqlite'
            with open_db(path) as left:
                initialize(left)
                dispatch(left, 'register', schedule())
                dispatch(left, 'append', {'pass': 'perigee', 'feed': 'backup',
                                          'offset': 0, 'hex': repair[:edge].hex()})
            with open_db(path) as right:
                result = dispatch(right, 'append', {'pass': 'perigee', 'feed': 'backup',
                                                     'offset': edge, 'hex': repair[edge:].hex()})
                self.assertEqual((result['accepted'], result['faults']), (1, 0))
                check = dispatch(right, 'verify-frame', {'pass': 'perigee', 'feed': 'backup', 'start': 2})
            self.assertEqual(check['counter'], 12)
            self.assertEqual(check['span']['stop'], len(repair))

    def test_feeds_can_have_equal_offsets_without_collision(self):
        self.seed(backup=True)
        main = self.op('raw', feed='live-rf', start=0, stop=2)
        secondary = self.op('raw', feed='backup-rf', start=0, stop=2)
        self.assertNotEqual(main['hex'], secondary['hex'])

    def test_receiver_proves_same_frames_after_multiple_process_sized_chunks(self):
        wire, _ = pass_wire()
        expected = []
        for chunk_sizes in ([len(wire)], [1] * len(wire), [19, 3, 52, len(wire) - 74]):
            with open_db(':memory:') as database:
                initialize(database)
                dispatch(database, 'register', schedule())
                position = 0
                for size in chunk_sizes:
                    part = wire[position:position + size]
                    dispatch(database, 'append', {'pass': 'perigee', 'feed': 'live-rf',
                                                  'offset': position, 'hex': part.hex()})
                    position += size
                self.assertEqual(position, len(wire))
                frames = dispatch(database, 'frames', {'pass': 'perigee'})
                expected.append(frames)
                for entry in frames:
                    result = dispatch(database, 'verify-frame', {'pass': 'perigee', 'feed': 'live-rf',
                                                                 'start': entry['span']['start']})
                    self.assertEqual(result['span'], entry['span'])
        self.assertEqual(expected[0], expected[1])
        self.assertEqual(expected[0], expected[2])
