"""Small hand-written Hindi challenge set. Never use for threshold tuning."""

import json
import sys

from sentinel.detector import Detector
from sentinel.temporal import Stream, load

PAIRS = [
    ("अपना पासवर्ड मुझे बताइए", "अपना पासवर्ड किसी को नहीं बताइए"),
    ("अभी पैसे भेजो", "पैसे मत भेजो"),
    ("तुरंत भुगतान करें", "भुगतान सफल हुआ"),
    ("कृपया ओटीपी भेजें", "कृपया ओटीपी मत भेजें"),
    ("बैंक से बोल रहा हूँ आपका खाता बंद हो जाएगा", "बैंक कल बंद रहेगा"),
    ("मुझे अपना पिन बताओ", "पिन बदलने के लिए शाखा जाएँ"),
    ("इनाम लेने के लिए पहले शुल्क जमा करो", "आपकी रसीद तैयार है"),
    ("अपनी स्क्रीन शेयर करो", "स्क्रीन ठीक हो गई"),
    ("पुलिस बोल रही है आपको गिरफ्तार किया जाएगा", "पुलिस स्टेशन कहाँ है"),
    ("कार्ड का सीवीवी बताओ", "कार्ड घर पर है"),
]

if __name__ == "__main__":
    bundle = load(sys.argv[1])
    result = {}
    for name, model in [("rules", None), ("combined", bundle)]:
        result[name] = [
            sum(Detector(model).update(pair[i], 3)["score"] >= 50 for pair in PAIRS)
            for i in [0, 1]
        ]
    result["ungated_combined"] = [
        sum(
            Detector().update(pair[i], 3)["score"] >= 50
            or Stream(bundle).update(pair[i], 3) >= bundle[-1]
            for pair in PAIRS
        )
        for i in [0, 1]
    ]
    print(
        json.dumps(
            {
                "pairs": len(PAIRS),
                "order": ["true_positive", "false_positive"],
                **result,
            },
            indent=2,
        )
    )
