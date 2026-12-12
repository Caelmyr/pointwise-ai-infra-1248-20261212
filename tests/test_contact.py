from orbitrelay.demonstration import schedule
from orbitrelay.store import RelayError
from support import RelayCase


class TestContact(RelayCase):
    def test_replay_identical_plan(self):
        data = schedule()
        self.assertEqual(self.op('register', **data), data)

    def test_pass_identifier_cannot_change_clock(self):
        with self.assertRaisesRegex(RelayError, 'already reserves'):
            self.op('register', **schedule(stop=105))

    def test_overlap_rejected_for_same_spacecraft_and_channel(self):
        with self.assertRaisesRegex(RelayError, 'already assigned'):
            self.op('register', **schedule(name='shadow'))

    def test_other_virtual_channel_can_overlap(self):
        self.op('register', **{**schedule(name='shadow'), 'channel': 4})
        result = self.op('receiver-plan', satellite='sol-8', start=99, stop=107)
        self.assertEqual(result['unobserved_ticks'], 2)
        self.assertEqual(result['segments'][1]['ticks'], 6)
        self.assertEqual([item['channel'] for item in result['segments'][1]['receivers']], [3, 4])

    def test_schedule_clips_half_open_contacts(self):
        result = self.op('schedule', satellite='sol-8', start=105, stop=108)
        self.assertEqual(result['contacts'][0]['intersection'], dict(start=105, stop=106))
        result = self.op('schedule', satellite='sol-8', start=106, stop=108)
        self.assertEqual(result['contacts'], [])

    def test_bad_counter_span_is_rejected(self):
        with self.assertRaisesRegex(RelayError, 'invalid contact counter window'):
            self.op('register', **schedule(name='invalid', after=10))

    def test_query_cannot_cross_planned_end(self):
        with self.assertRaisesRegex(RelayError, 'exceeds the contact clock'):
            self.op('timeline', start=103, stop=107)

    def test_same_valid_channel_can_be_used_by_different_craft(self):
        alternate = {**schedule(name='relay-x'), 'satellite': 'sol-9'}
        self.assertEqual(self.op('register', **alternate), alternate)
        active = self.op('receiver-plan', satellite='sol-9', start=100, stop=101)
        self.assertEqual(active['segments'][0]['receivers'][0]['pass'], 'relay-x')
