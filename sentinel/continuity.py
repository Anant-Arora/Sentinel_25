"""Per-listener streaming diagnostics without storing transcripts."""
from collections import deque
from math import ceil


class Continuity:
    def __init__(self, window):
        self.window = window
        self.last = None
        self.previous = 0
        self.pending_gap = False
        self.latency = deque(maxlen=40)
        self.skipped = 0
        self.onset = None

    def advance(self, second):
        gap = self.last is not None and second - self.last != self.window
        if gap:
            self.skipped += max(0, int((second-self.last)/self.window)-1)
            self.pending_gap = True
            self.previous = 0
            self.onset = None
        self.last = second
        return gap

    def observe(self, score, audio, ms):
        self.latency.append(ms)
        active = score >= 50
        if not active:
            self.onset = None
            phase = "cleared" if self.previous >= 50 else "monitoring"
        elif self.previous < 50:
            self.onset = self.last
            phase = "onset"
        elif score >= 80 > self.previous:
            phase = "escalated"
        else:
            phase = "continuing"
        self.previous = score
        quality = "clipping" if audio[3] > .02 else "low activity" if audio[2] < .12 else "normal"
        data = dict(phase=phase, signal=quality, skipped=self.skipped, reset=self.pending_gap,
                    since=self.onset, p95=sorted(self.latency)[ceil(.95*len(self.latency))-1])
        self.pending_gap = False
        return data
