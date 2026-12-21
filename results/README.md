# CallGuard ML experiments

## Run the experimental model

Use the root setup with Python 3.12. Install a CPU build of PyTorch if needed. These experiments used PyTorch 2.7.1+cpu, scikit-learn 1.8.0 and NumPy 2.3.5. The optional encoder downloads on first use. The default Docker image runs the lighter rule path.

```bash
python -m pip install -r requirements-temporal.txt
export SENTINEL_MODEL=models/temporal.npz
python -c "from sentinel.temporal import encoder; encoder()"
python -m uvicorn sentinel.server:app --ws-max-size 100000
```

On PowerShell use `$env:SENTINEL_MODEL = "models/temporal.npz"`. Unset it to use the default rules. The checkpoint contains numeric arrays loaded with pickle disabled. SHA-256 is `0f4b97b165b6c0c2cbf1c7e5fb0903be5910f733982ab2f8d12cb964d12653f1`.

## Text benchmark

[Full metrics](benchmark.json) count one prediction per example. An alarm anywhere in a sequence counts as positive. The English test contains 160 positive and 159 negative dialogues. The Hinglish test contains 127 positive and just 22 negative single messages.

| System | English F1 | English false alarms | Hinglish F1 | Hinglish false alarms |
|---|---:|---:|---:|---:|
| Context rules | .3960 | 2 | .0462 | 0 |
| Character TF-IDF + logistic regression | .9786 | 7 | .9585 | 11 |
| Mean MiniLM + logistic regression | .9581 | 14 | .9721 | 2 |
| MiniLM + causal GRU | .9552 | 15 | .9840 | 0 |
| Rules with GRU caution | .9496 | 17 | .9840 | 0 |

The simpler TF-IDF classifier won on English F1. The GRU performed best on the short Hinglish examples where it has no sequence history to exploit. These comparisons do not establish a benefit from recurrent memory. English first-turn detections may reflect script style. There are no annotations marking when fraud becomes observable, so the median turn cannot establish early protection. A zero count on 22 negatives still leaves substantial uncertainty.

### Sources and splits

- [436-4/scam-dialogue](https://huggingface.co/datasets/436-4/scam-dialogue) supplies 1,600 synthetic English dialogues. Only caller turns enter the classifier.
- [ysangam/Indian_Cyber_Scam_PhoneCall_Hinglish_Dataset](https://huggingface.co/datasets/ysangam/Indian_Cyber_Scam_PhoneCall_Hinglish_Dataset) supplies 10,000 labelled entries with many repeats. Use as templated text. Ignore metadata including duration, topic and urgency.
- Both source cards list Apache-2.0. No source CSV is redistributed. [corpus.py](../sentinel/corpus.py) records revisions, verifies file digests, masks numbers and email patterns, removes duplicate sequences and groups connected examples at character four-gram cosine similarity ≥ .86. The similarity vocabulary is used only to split examples. Near matches below that cutoff and speaker overlap remain possible.
- Distinct English test examples retain priority. English training neighbors of test examples are excluded. Hinglish test groups and the pooled development groups use seeded stratified group splits. Final training and development sizes are 1,479 and 370. The evaluation does not include independent human calls.

### Model and protocol

The [multilingual MiniLM encoder](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2) produces normalized 384-dimensional turn embeddings. A 48-unit unidirectional GRU learns from final call labels using 12 epochs of AdamW and binary cross entropy. No positive call label is copied onto earlier turns. The encoder stays frozen. Final GRU logits use a logistic calibration fit on development examples. Prefix scores remain uncalibrated for early decisions.

The three learned systems independently select a threshold targeting at most 5% of development negatives ever flagged. This target does not constrain the combined rules or guarantee test performance. The live GRU adds a caution at most and never cancels a rule alert. Its state resets after a gap greater than 18 seconds or a Devanagari window. The benchmark simulates one caller turn every three seconds. Live windows can instead cut across words or combine multiple phrases.

## Hindi challenge

The [20 hand-written Hindi controls](../experiments/hindi.py) exposed eight false alarms among ten benign phrases with the unrestricted model. Devanagari windows now use rules alone, detecting nine of ten positive prompts with zero false alarms on these same controls. This was a development decision informed by those examples. It requires a fresh independent test. See [counts](hindi.json).

## Reproduce

```bash
python -m unittest discover -s tests -v
OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1 python -m sentinel.benchmark --output temporal.npz
python -m experiments.hindi models/temporal.npz
npm install --prefix .local-data mespeak@2.0.2
NODE_PATH=.local-data/node_modules node experiments/voices.cjs
OMP_NUM_THREADS=1 ASR_THREADS=1 OPENBLAS_NUM_THREADS=1 python -m experiments.audio
```

The scripts print JSON. Keep the raw CSV cache private. CPU kernels can yield small differences. The browser smoke test in the root README also works with the experimental server.

## Audio diagnostic and live policy

[Audio results](audio.json) use 48 synthesized three-second English clips from 12 positive/negative pairs at two voice settings. The same voices occur across folds. With Whisper base and the initial single-window GRU-plus-rules policy, 18/24 positive and 19/24 negative clips triggered alerts. Warm median and p95 compute times were 1.15 and 1.53 seconds, excluding audio collection, network and UI. Cold start took 10.30 seconds on this CPU runtime. These figures are environment-specific. For the separate four-fold experiment, adding the five acoustic features to the TF-IDF caution path lowered combined F1 from .5294 to .5143. Acoustic fusion stays off by default. Single-window delay fields have no timing interpretation.

That diagnostic prompted a **post-hoc change**. In live temporal mode, learned caution requires two consecutive threshold hits within six seconds and at least one recent tactic cue. High-risk rules remain immediate. The combined row above and the audio report describe the earlier unrestricted policy. See [confirmation results](confirmation.json) for the revised policy on the same text splits. It detected 151/160 English positives with 2/159 false alarms. All Hinglish examples are single turns, so only the rules could trigger, catching 3/127. Single-clip audio similarly falls back to the rules, catching 9/24 positives with 1/24 false alarms. These exploratory checks informed development. The revised policy still needs independent, multi-turn, consented audio for all three language settings.

Run `python -m experiments.confirmation models/temporal.npz` after the benchmark to reproduce the text check. The model only contributes caution when explicitly enabled. Do not rely on this prototype to establish caller identity.
