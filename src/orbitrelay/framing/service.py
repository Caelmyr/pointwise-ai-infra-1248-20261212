"""Bounded stream scanner with a serializable cursor and partial frame."""
from ..store import RelayError
from .codec import encode
from .contracts import ESC, MARK, MAX_BODY, Fault, Span, parse_frame


class Scanner:
    def __init__(self, feed, offset=0, origin=None, data=b'', escaped=False, broken=None):
        self.feed = feed
        self.offset = offset
        self.origin = origin
        self.data = bytearray(data)
        self.escaped = escaped
        self.broken = broken

    def _begin(self, position):
        self.origin = position
        self.data.clear()
        self.escaped = False
        self.broken = None

    def _take(self, value):
        if self.broken is not None:
            return
        if self.escaped:
            if value not in (ESC ^ 0x20, MARK ^ 0x20):
                self.broken = 'bad-escape'
                return
            self.data.append(value ^ 0x20)
            self.escaped = False
        elif value == ESC:
            self.escaped = True
        else:
            self.data.append(value)
        if len(self.data) > MAX_BODY:
            self.data.clear()
            self.broken = 'oversize-frame'

    def _close(self, position):
        if self.origin is None or not (self.data or self.escaped or self.broken):
            return None
        span = Span(self.feed, self.origin, position + 1)
        if self.broken or self.escaped:
            return Fault(self.broken or 'dangling-escape', span)
        try:
            return parse_frame(self.data, span)
        except RelayError as error:
            return Fault(str(error), span)

    def feed_bytes(self, chunk):
        events = []
        for index, value in enumerate(chunk, self.offset):
            if value == MARK:
                event = self._close(index)
                if event is not None:
                    events.append(event)
                self._begin(index)
            elif self.origin is not None:
                self._take(value)
        self.offset += len(chunk)
        return events

    def finish(self):
        if self.origin is not None and (self.data or self.escaped or self.broken):
            ending = Fault(self.broken or 'truncated-frame', Span(self.feed, self.origin, self.offset))
            self._begin(None)
            return ending
        self._begin(None)
        return None

    def checkpoint(self):
        return self.offset, self.origin, bytes(self.data), self.escaped, self.broken


def certify_frame(frame, wire_bytes):
    """Check that a published half-open evidence span really names this frame."""
    length = frame.span.stop - frame.span.start
    if len(wire_bytes) != length or not wire_bytes or wire_bytes[0] != MARK or wire_bytes[-1] != MARK:
        return {'verified': False, 'reason': 'incorrect-wire-boundary'}
    scanner = Scanner(frame.span.feed, offset=frame.span.start)
    entries = scanner.feed_bytes(wire_bytes)
    if len(entries) != 1:
        return {'verified': False, 'reason': 'range-does-not-hold-one-frame'}
    entry = entries[0]
    if isinstance(entry, Fault):
        return {'verified': False, 'reason': entry.reason}
    if entry != frame:
        return {'verified': False, 'reason': 'frame-address-or-payload-differs'}
    return {'verified': True, 'span': entry.span.payload(), 'counter': entry.counter}
