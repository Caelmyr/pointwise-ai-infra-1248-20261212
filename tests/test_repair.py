from orbitrelay.demonstration import pass_wire
from orbitrelay.framing.service import encode as frame
from orbitrelay.store import RelayError
from support import RelayCase


class TestRepair(RelayCase):
    def check(self, start=12, stop=13):
        return self.op('repair-check', feed='backup-rf', start=start, stop=stop)

    def test_repair_uses_original_sides_and_copy_middle(self):
        self.seed(backup=True)
        result = self.check()
        self.assertEqual(result['verified_counters'], [12])
        (interval,) = result['affected']
        self.assertEqual(interval['affected'], dict(start=101, stop=103))
        self.assertEqual(interval['right_anchor'], 103)
        fixed = interval['reconstruction']['events']
        self.assertEqual([item['position'] for item in fixed], [1000, 1007, 1009])
        self.assertEqual(fixed[1]['label'], '~日')
        self.assertEqual([item['span']['feed'] for item in fixed[1]['frames']],
                         ['live-rf', 'backup-rf', 'live-rf'])
        self.assertEqual(fixed[2]['dependency'], dict(start=100, stop=103))

    def test_hole_evidence_identifies_exact_neighbor_records(self):
        self.seed()
        result = self.op('explain-hole', counter=12)
        self.assertEqual(result['status'], 'copy-eligible')
        self.assertEqual((result['left']['counter'], result['right']['counter']), (11, 13))
        self.assertEqual(result['left']['tick'], result['right']['tick'])

    def test_legal_crc_wrong_tick_cannot_fill_bounded_hole(self):
        self.seed()
        self.receive(frame(3, 12, 102, 1, 3, '~日'.encode()[:2]), feed='backup-rf')
        result = self.check()
        self.assertEqual(result['verified_counters'], [])
        self.assertEqual(result['decisions'][0]['verdict'], 'wrong-fragment-address')
        self.assertEqual(result['supplied_but_unverified'], [12])

    def test_other_source_cannot_replace_conflicting_primary_counter(self):
        self.seed()
        self.receive(frame(3, 10, 100, 0, 1, b'A'+bytes(4)), feed='backup-rf')
        result = self.check(10, 13)
        self.assertEqual(result['decisions'][0]['verdict'], 'conflicting-primary')
        self.assertEqual(result['still_missing'], [12])

    def test_secondary_conflicting_versions_have_no_admissible_winner(self):
        self.seed()
        _, copy = pass_wire()
        other = frame(3, 12, 101, 1, 3, b'zz')
        self.receive(copy + other, feed='backup-rf')
        result = self.check()
        self.assertEqual(result['decisions'][0]['verdict'], 'ambiguous-copy')
        self.assertEqual(result['affected'], [])

    def test_same_feed_and_outside_window_rejected(self):
        with self.assertRaisesRegex(RelayError, 'separate'):
            self.op('repair-check', feed='live-rf', start=12, stop=13)
        with self.assertRaisesRegex(RelayError, 'exceeds the contact'):
            self.check(9, 13)

    def test_copy_of_an_existing_frame_cannot_claim_the_primary_provenance(self):
        self.seed()
        primary, _ = pass_wire()
        self.receive(b'copy' + primary, feed='backup-rf')
        result = self.check(10, 11)
        self.assertEqual(result['decisions'][0]['verdict'], 'duplicate')
        self.assertFalse(result['affected'])

    def test_matching_right_counter_with_invalid_body_is_not_certified(self):
        self.seed()
        self.receive(frame(3, 12, 101, 1, 3, b'\xff'), feed='backup-rf')
        candidate = self.check()
        self.assertEqual(candidate['verified_counters'], [])
        self.assertEqual(candidate['decisions'][0]['verdict'], 'packet-label-invalid-utf8')

    def test_incomplete_copy_does_not_accidentally_complete_multi_hole_packet(self):
        pieces = [b'A\x00', b'\x00', b'\x00', b'\x0cOK']
        primary = frame(3, 10, 100, 0, 4, pieces[0]) + frame(3, 13, 100, 3, 4, pieces[3])
        self.receive(primary)
        first_copy = frame(3, 11, 100, 1, 4, pieces[1])
        self.receive(first_copy, feed='backup-rf')
        incomplete = self.check(11, 13)
        self.assertEqual(incomplete['verified_counters'], [])
        self.assertEqual(incomplete['still_missing'], [12])
        self.assertEqual(incomplete['supplied_but_unverified'], [11])
        self.assertEqual(incomplete['affected'], [])
        second_copy = frame(3, 12, 100, 2, 4, pieces[2])
        self.receive(second_copy, feed='backup-rf', offset=len(first_copy))
        complete = self.check(11, 13)
        self.assertEqual(complete['verified_counters'], [11, 12])
        fixed = complete['affected'][0]['reconstruction']['events'][0]
        self.assertEqual((fixed['position'], fixed['label']), (12, 'OK'))
        self.assertEqual([item['span']['feed'] for item in fixed['frames']],
                         ['live-rf', 'backup-rf', 'backup-rf', 'live-rf'])

    def test_repair_counter_window_closes_at_exclusive_stop(self):
        self.seed()
        _, copy = pass_wire()
        self.receive(copy, feed='backup-rf')
        report = self.check(11, 12)
        self.assertEqual(report['decisions'], [])
        self.assertEqual(report['verified_counters'], [])
        report = self.check(12, 13)
        self.assertEqual(report['verified_counters'], [12])
