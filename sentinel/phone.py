"""Extra corroboration for English automated-call prompts, never a fraud verdict."""

import re

from .detector import CAUTION, normalize, phrase

PROMPT = phrase(
    r"press(?:ing)? (?:[•]+|one|two|three|four|five|six|seven|eight|nine|zero|a key|the number|\w+ to)|call (?:us )?back|return (?:our|this|the) call|contact (?:our|this) (?:office|department)"
)
SUBJECT = phrase(
    r"account|identity|social security|personal information|bank|tax|refund|credit card|loan|payment|microsoft|windows|computer|warranty|insurance|subscription|amazon|purchase|order|delivery|package|department|customer service|officer|government|legal|debt|charges|discount|benefits|eligible|qualified|interest rate|medical|offer|representative"
)
ALARM = phrase(
    r"compromised|suspicious|criminal|lawsuit|warrant|arrest|legal action|enforcement|fraudulent|unauthorized|suspend(?:ed)?|blocked|hijack(?:ed)?|expired|expir(?:ing|es)|unusual activity|investigation|breach|final (?:notice|warning)|urgent"
)
OPT_OUT = phrase(
    r"unsubscribe|opt out|do not call|remove (?:your|my|this)|stop receiving|no longer"
)
CLAUSES = re.compile(r"[.!?;।]|\bbut\b")


def phone_evidence(recent):
    # Join adjacent windows to recover split ASR phrases. Limit each join to 6s.
    flags = set()
    prior = ""
    last = None
    for second, text, _ in recent:
        text = normalize(text)
        joined = (
            (prior + " " + text) if last is not None and second - last <= 6 else text
        )
        for clause in CLAUSES.split(joined):
            if CAUTION.search(clause) or OPT_OUT.search(clause):
                continue
            for cue, pattern in (
                ("Response prompt", PROMPT),
                ("Service or account", SUBJECT),
                ("Risk claim", ALARM),
            ):
                if pattern.search(clause):
                    flags.add(cue)
        prior, last = text, second
    return flags
