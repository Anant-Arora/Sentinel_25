# Phase 7 · External phone-audio evaluation

## Results

| Policy | Spam caught / 26 | False alarms / 20 ordinary | False alarms / 19 promotional | Main holdout F1 | Median first warning among detections |
|---|---:|---:|---:|---:|---:|
| Original rules | 3 | 0 | 1 | 0.2069 | 18 s |
| Original rules + GRU | 10 | 2 | 2 | 0.5263 | 15 s |
| English context rules | 19 | 0 | 1 | 0.8444 | 15 s |
| English context rules + GRU | 19 | 0 | 2 | 0.8444 | 12 s |

The context rules account for the improvement in detection count. With those rules the GRU warned by 12 seconds on 11 spam recordings versus 9 without it, at the cost of one additional promotional false alarm. These are separate recordings from the main holdout. The GRU plus context missed 7 spam recordings. Its 95% Wilson interval for recall is 53.9% to 86.3%. Zero ordinary false alarms still permits an upper bound of 16.1%. Intervals assume independent examples.

A post-hoc sensitivity check excluded one test transcript with character four-gram TF-IDF cosine similarity of at least 0.86 to development material. The revised GRU policy then caught 18/25 with 0/20 ordinary false alarms, F1 0.8372. The comparison is exploratory and is not a prevalence-adjusted estimate for real callers.

The main evaluation consumed 427 full windows. Median transcription time was 1.965 seconds, p95 was 3.165 seconds and 27 windows exceeded three seconds. The 12-second median warning position excludes compute delay. There is no end-to-end latency guarantee. No independent labelled Hindi or Hinglish scam audio was verified.

[Machine-readable metrics](phase7.json) include development and holdout results. Rate arrays give the point estimate followed by lower and upper Wilson limits. The distinct subset overlaps the main holdout and must not be added to it.

## Protocol

The evaluation replays audio from Dynamic-SUPERB's [Robocall](https://huggingface.co/datasets/DynamicSuperb/FraudRobocallRecognition_Robocall), [CallHome](https://huggingface.co/datasets/DynamicSuperb/FraudRobocallRecognition_CallHome) and [Promo](https://huggingface.co/datasets/DynamicSuperb/FraudRobocallRecognition_Promo) test files. Their task is spam detection. The labels do not verify fraud, financial loss, caller intent or exactly when a warning should occur. We distribute code and aggregate counts only.

- Development used every third row starting at zero from Robocall and CallHome, 13 spam and 10 non-spam. The remaining 26 spam and 20 non-spam recordings stayed out of rule development. All 19 Promo recordings were reserved for a separate false-alarm check.
- The [runner](../experiments/external.py) checks file hashes, validates labels and rejects duplicate audio bytes. Speaker independence is unknown. Dataset and class are confounded. Results may reflect recording conditions or automated versus human speech.
- Each recording starts with clean state. Replay uses mono 16 kHz, complete three-second windows, English Whisper base with CPU int8, silence filtering and the live masking rules. The final partial window is omitted as in the live client. All four policies see the same recognized text. Any score of 50 or above counts as one recording-level alert.
- The comparison uses the existing rules and the existing MiniLM/GRU checkpoint, each with and without extra English phone context. The added policy checks for combinations of keypad or callback requests, account or service language and risk claims. It ignores explicit opt-outs in the same clause and can recognize short phrases split across windows. A repeated model prediction needs corroboration beyond a generic request or urgency alone. No checkpoint was retrained on the evaluation sources.
- Timing measures CPU transcription under concurrent replay, including startup, with five workers on the main files and two on Promo. It excludes transport, temporal inference and rendering. Offline replay retains all complete windows. A live server may skip windows under load. The first warning timestamp denotes audio consumed, conditional on detection.

## Reproduction

From the repository root with Python 3.12 and CPU PyTorch installed, run the following. The first run downloads the pinned datasets and models. Changing worker count affects timing.

```bash
python -m pip install -r requirements-validation.txt
ASR_THREADS=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 python -m experiments.external --workers 5
python -m unittest discover -s tests -v
```

To try the opt-in policy on a trusted local server after building the frontend, choose English in the room. Remove SENTINEL_MODEL for context rules alone. WARM_MODELS preloads model weights before accepting calls. It does not guarantee a latency budget.

```bash
PHONE_CONTEXT=1 WARM_MODELS=1 SENTINEL_MODEL=models/temporal.npz python -m uvicorn sentinel.server:app --ws-max-size 100000
```
