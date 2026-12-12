import unittest

from orbitrelay.demonstration import pass_wire, scanner_run
from orbitrelay.framing.contracts import Fault, MAX_BODY, Span
from orbitrelay.framing.service import certify_frame, encode, Scanner


class TestFraming(unittest.TestCase):
    def test_every_possible_cut_has_identical_absolute_ranges(self):
        primary, copy = pass_wire()
        data = b'n' + primary + copy[2:]
        reference = scanner_run(data, [len(data)])
        for index in range(1, len(data)):
            self.assertEqual(scanner_run(data, [index]), reference, f'stream cut at {index}')
        self.assertEqual(scanner_run(data, [1] * len(data)), reference)
        self.assertEqual(reference[0].span.start, 1)

    def test_dangling_escape_does_not_consume_next_frame(self):
        bad = b'\x7e\x7d\x7e'
        good = encode(3, 10, 100, 0, 1, b'fix')
        fault, recovered = scanner_run(bad + good, [2, 1])
        self.assertEqual(fault, Fault('dangling-escape', Span('bench', 0, 3)))
        self.assertEqual(recovered.span.start, len(bad))
        self.assertEqual(recovered.data, b'fix')

    def test_crc_error_keeps_exact_corrupted_range(self):
        raw = bytearray(encode(3, 10, 100, 0, 1, b'B'))
        raw[1] ^= 1
        expected = [Fault('crc-failure', Span('bench', 0, len(raw)))]
        self.assertEqual(scanner_run(raw, [len(raw)]), expected)

    def test_clip_detects_shortened_wire_range(self):
        raw = encode(3, 10, 100, 0, 1, b'~}')
        (original,) = scanner_run(raw, [2])
        self.assertTrue(certify_frame(original, raw)['verified'])
        self.assertFalse(certify_frame(original, raw[1:])['verified'])

    def test_overlong_body_is_bounded_until_a_delimiter(self):
        decoder = Scanner('rain')
        self.assertEqual(decoder.feed_bytes(b'\x7e' + b'n' * (40 * MAX_BODY)), [])
        self.assertEqual(len(decoder.data), 0)
        (event,) = decoder.feed_bytes(b'\x7e')
        self.assertEqual(event.reason, 'oversize-frame')
        self.assertEqual(event.span.stop, 40 * MAX_BODY + 2)

    def test_invalid_escape_and_clean_close_are_distinct(self):
        fault, = scanner_run(b'\x7e\x7dXa\x7e', [2])
        self.assertEqual(fault.reason, 'bad-escape')
        self.assertEqual(scanner_run(b'\x7e\x7e', [1]), [])

    def test_incomplete_crc_has_trailing_absolute_bounds(self):
        raw = encode(3, 10, 100, 0, 1, b'~}')[:-1]
        result, = scanner_run(b'outside' + raw, [2, 7, 3])
        self.assertEqual(result, Fault('truncated-frame', Span('bench', 7, len(raw) + 7)))

    def test_marker_can_close_old_and_open_next(self):
        first = encode(3, 10, 100, 0, 1, b'one')
        second = encode(3, 11, 101, 0, 1, b'two')
        left, right = scanner_run(first + second[1:], [len(first)])
        self.assertEqual(left.span.stop - 1, right.span.start)
        self.assertEqual(right.data, b'two')
