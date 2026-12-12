from orbitrelay.framing.service import encode as frame
from orbitrelay.packets.service import encode as packet
from support import RelayCase


class TestOrbit(RelayCase):
    def test_missing_packet_changes_next_complete_delta(self):
        self.seed()
        result = self.op('timeline', start=100, stop=105)['events']
        self.assertEqual(result[1]['reason'], 'missing-parts')
        self.assertEqual(result[2]['reason'], 'unproven-delta-predecessor')
        self.assertEqual(result[3]['position'], 2000)
        self.assertEqual(result[4]['position'], 1997)

    def test_validated_interval_includes_support_before_requested_page(self):
        self.seed()
        result = self.op('timeline', start=104, stop=106)
        self.assertEqual([item['tick'] for item in result['prior_support']], [103])
        self.assertEqual(result['events'][1]['dependency'], dict(start=103, stop=106))
        self.assertEqual(result['events'][1]['position'], 2002)

    def test_counter_discontinuity_blocks_numerically_present_delta(self):
        one = frame(3, 10, 100, 0, 1, packet('A', 80, 'fix'))
        gap = frame(3, 12, 101, 0, 1, packet('D', 1, 'tick'))
        self.receive(one + gap)
        result = self.op('trace', tick=101)
        self.assertFalse(result['usable'])
        self.assertEqual(result['event']['reason'], 'unproven-delta-predecessor')

    def test_two_disjoint_anchor_chains_keep_distinct_validity_intervals(self):
        self.seed()
        result = self.op('coverage')['intervals']
        self.assertEqual([item['kind'] for item in result], ['point', 'gap', 'gap', 'point'])
        self.assertEqual(result[-1], {'anchor': 103, 'kind': 'point', 'start': 103, 'stop': 106})

    def test_point_trace_returns_calibration_packets_not_only_the_last_frame(self):
        self.seed()
        result = self.op('trace', tick=105)
        self.assertEqual([item['tick'] for item in result['inputs']], [103, 104, 105])
        self.assertEqual([item['scalar'] for item in result['inputs']], [2000, -3, 5])
        self.assertEqual(result['position'], 2002)

    def test_wire_footprint_merges_shared_delimiter_once(self):
        one = frame(3, 10, 100, 0, 1, packet('A', 80, 'fix'))
        two = frame(3, 11, 101, 0, 1, packet('D', 2, 'second'))
        wire = one + two[1:]
        self.receive(wire)
        result = self.op('footprint', start=101, stop=102)['feeds']['live-rf']
        self.assertEqual(result, {'bytes': len(wire), 'spans': [dict(start=0, stop=len(wire))]})

    def test_missing_clock_tick_invalidates_chain_even_if_rf_ids_adjacent(self):
        data = frame(3, 10, 100, 0, 1, packet('A', 1, 'initial'))
        data += frame(3, 11, 102, 0, 1, packet('D', 2, 'gap'))
        self.receive(data)
        self.assertEqual(self.op('timeline', start=101, stop=103)['events'][1]['type'], 'gap')

    def test_point_footprint_excludes_following_independent_anchor(self):
        self.seed()
        witness = self.op('trace', tick=100)['inputs'][0]['frames'][0]['span']
        limited = self.op('footprint', start=100, stop=103)['feeds']['live-rf']
        self.assertEqual(limited['spans'], [dict(start=witness['start'], stop=witness['stop'])])
        self.assertEqual(limited['bytes'], witness['stop'] - witness['start'])
