"""Causal, per-listener evidence aggregation. Scores are ordinal, never probabilities."""

import re
import unicodedata
from collections import deque

import numpy as np


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def phrase(options):
    return re.compile(
        r"(?<![\w\u0900-\u097f])(?:" + options + r")(?![\w\u0900-\u097f])"
    )


CUES = {
    "Credentials": phrase(
        r"o[. -]?t[. -]?p|one[ -]time (?:password|code)|password|pin|cvv|verification code|ओटीपी|ओ टी पी|पासवर्ड|पिन|सीवीवी"
    ),
    "Disclosure request": phrase(
        r"tell|share|send|give|read|provide|confirm|bata(?:o|iye|na|ye)|bhej(?:o|iye)|do mujhe|बताओ|बताइए|बताएं|भेजें|भेजो|साझा|शेयर|दीजिए"
    ),
    "Impersonation cue": phrase(
        r"bank|police|kyc|customs|cbi|rbi|बैंक|पुलिस|केवाईसी|सीबीआई"
    ),
    "Time pressure": phrase(
        r"now|immediately|urgent|within minutes|abhi|jaldi|turant|अभी|तुरंत|जल्दी"
    ),
    "Threat": phrase(
        r"arrest|block(?:ed)?|suspend(?:ed)?|legal action|band ho|गिरफ्तार|ब्लॉक|बंद हो|गिरफ़्तार"
    ),
    "Payment demand": phrase(
        r"transfer|pay|send money|paise bhejo|पैसे भेजो|भुगतान|ट्रांसफर|gift card"
    ),
    "Remote access": phrase(
        r"anydesk|remote access|share (?:your )?screen|screen share|स्क्रीन शेयर"
    ),
}
CAUTION = phrase(
    r"never|do not|don't|don’t|must not|should not|no one will ask|mat|nahi|नहीं|मत"
)
MASK = re.compile(r"\d(?:[\s.-]?\d)*|[\w.+-]+@[\w.-]+")


def cues(text):
    found = set()
    for clause in re.split(r"[!?,;।]|\.(?:\s|$)|\b(?:but|lekin)\b", normalize(text)):
        if CAUTION.search(clause):
            continue
        found.update(name for name, pattern in CUES.items() if pattern.search(clause))
    return found


def acoustics(x):
    """Frame statistics independent of speaker identity."""
    frames = np.asarray(x, dtype=np.float32).reshape(-1, 320)
    rms = np.sqrt(np.mean(frames**2, axis=1))
    return [
        float(rms.mean()),
        float(rms.std()),
        float((rms > 0.008).mean()),
        float((np.abs(frames) > 0.98).mean()),
        float(np.mean(np.diff(np.signbit(frames), axis=1))),
    ]


class Detector:
    def __init__(self, model=None, *, phone_context=False):
        self.phone_context = phone_context
        self.model = model
        self.history = deque(maxlen=8)
        self.last_hit = None
        self.peak = 0
        self.stream = None

    def update(self, text, second, audio=None):
        text = MASK.sub("•••", text.strip())[:500]
        if self.history and not 0 < second - self.history[-1][0] <= 18:
            self.history.clear()
            self.stream = None
            self.last_hit = None
        self.history.append((second, text, cues(text)))
        recent = [(s, t, c) for s, t, c in self.history if 0 <= second - s <= 18]
        evidence = set().union(*(r[2] for r in recent))
        score = min(45, 12 * len(evidence))
        reason = "No strong pattern detected"
        for required, value, label in [
            ({"Time pressure", "Impersonation cue"}, 50, "Authority and urgency"),
            ({"Threat", "Impersonation cue"}, 65, "Threat with claimed authority"),
            ({"Payment demand", "Time pressure"}, 85, "Urgent payment request"),
            ({"Remote access", "Disclosure request"}, 90, "Remote access request"),
            ({"Credentials", "Disclosure request"}, 95, "Credential request"),
        ]:
            if required <= evidence:
                score, reason = value, label
        corroborated = False
        if self.phone_context:
            from .phone import phone_evidence

            flags = phone_evidence(recent)
            corroborated = bool(flags & {"Response prompt", "Risk claim"})
            if len(flags) >= 2 and score < 50:
                score, reason = 50, "Unverified call prompt or account warning"
                evidence.update(flags)
        if isinstance(self.model, tuple):
            from .temporal import Stream

            # Native-script Hindi was absent from the training sources.
            if re.search(r"[\u0900-\u097f]", text):
                self.stream = None
            elif self.stream is None:
                self.stream = Stream(self.model)
            hit = (
                self.stream is not None
                and self.stream.update(text, second) >= self.stream.threshold
            )
            confirmed = (
                hit and self.last_hit is not None and 0 < second - self.last_hit <= 6
            )
            self.last_hit = second if hit else None
            grounding = (
                evidence - {"Disclosure request", "Time pressure"}
                if self.phone_context
                else evidence
            )
            if confirmed and (grounding or corroborated) and score < 55:
                if corroborated:
                    evidence.update(flags)
                score, reason = (
                    55,
                    "Experimental conversation model flagged this sequence",
                )
        elif self.model is not None:
            from .research import predict

            estimate = predict(self.model, " ".join(r[1] for r in recent), audio)
            if estimate >= 0.75 and score < 55:
                score, reason = 55, "Experimental model flagged conversation"
        self.peak = max(self.peak, score)
        return {
            "text": text,
            "time": second,
            "score": score,
            "peak": self.peak,
            "reason": reason,
            "evidence": sorted(evidence),
            "level": "high"
            if score >= 80
            else "caution"
            if score >= 50
            else "monitoring",
        }
