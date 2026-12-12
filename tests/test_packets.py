from orbitrelay.framing.service import encode as frame
from orbitrelay.packets.service import encode as packet
from support import RelayCase


class TestPackets(RelayCase):
    def test_incomplete_packet_cannot_be_decoded_from_retained_sides(self):
        self.seed()
        result = self.op('packets', start=100, stop=104)
        self.assertEqual([item['tick'] for item in result['packets']], [100, 102, 103])
        self.assertEqual(result['faults'], [dict(tick=101, reason='missing-parts', counters=[12])])

    def test_utf8_split_on_spacecraft_fragment_reassembles_before_decode(self):
        wire = packet('A', 42, '🌙甲}')
        split = (wire[:6], wire[6:10], wire[10:])
        data = b''.join(frame(3, 10+i, 100, i, 3, part) for i, part in enumerate(split))
        self.receive(data)
        (decoded,) = self.op('packets')['packets']
        self.assertEqual(decoded['label'], '🌙甲}')
        self.assertEqual([item['counter'] for item in decoded['frames']], [10, 11, 12])
        self.assertEqual(decoded['scalar'], 42)

    def test_duplicate_counter_replay_uses_first_raw_provenance(self):
        raw = frame(3, 10, 100, 0, 1, packet('A', 42, 'same'))
        self.receive(raw + raw)
        result = self.op('packets')
        self.assertEqual(result['conflicts'], [])
        (record,) = result['packets']
        self.assertEqual(record['frames'][0]['span'], {'feed': 'live-rf', 'start': 0, 'stop': len(raw)})

    def test_conflicting_counter_is_quarantined(self):
        left = frame(3, 10, 100, 0, 1, packet('A', 42, 'one'))
        right = frame(3, 10, 100, 0, 1, packet('A', 11, 'other'))
        self.receive(left + right)
        result = self.op('packets')
        self.assertEqual(result['conflicts'], [10])
        self.assertEqual(result['packets'], [])

    def test_conflicting_groups_do_not_join_at_same_tick(self):
        data = frame(3, 10, 100, 0, 2, b'A') + frame(3, 12, 100, 1, 2, b'Z')
        self.receive(data)
        self.assertEqual(self.op('packets')['faults'][0]['reason'], 'inconsistent-fragment-group')
        self.assertEqual(self.op('gaps')['confirmed_fragments'], [])

    def test_invalid_utf8_reports_packet_even_after_good_envelope_crc(self):
        invalid_packet = packet('A', 12, '') + b'\xf0\x9f'
        self.receive(frame(3, 10, 100, 0, 1, invalid_packet))
        faults = self.op('packets')['faults']
        self.assertEqual(faults[0]['reason'], 'packet-label-invalid-utf8')
        self.assertEqual(self.op('feed', feed='live-rf')['faults'], [])

    def test_unknown_kind_is_local_to_one_tick(self):
        bad = frame(3, 10, 100, 0, 1, b'X\x00\x00\x00\x00')
        good = frame(3, 11, 101, 0, 1, packet('A', 99, 'new'))
        self.receive(bad + good)
        result = self.op('packets')
        self.assertEqual(result['faults'][0]['tick'], 100)
        self.assertEqual(result['packets'][0]['scalar'], 99)
