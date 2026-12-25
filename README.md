# CallGuard Sentinel

**Live, two-person voice calls with on-screen scam warnings.** This research prototype grew out of the Cybercup25 hackathon. It monitors the other participant in a CallGuard room. It cannot listen to ordinary SIM or third-party calls.

[Original hackathon demo](https://youtu.be/YU1fMJLZbEQ) · [Call interface](callguard-sentinel/src/App.tsx) · [Detection rules](sentinel/detector.py) · [Experiments](sentinel/research.py)

## Streaming diagnostics

[Continuity tracking](sentinel/continuity.py) isolates each listener. A skipped three-second window resets the evidence buffer and temporal model state while retaining the call's historical peak. After more than 18 seconds between speech updates, old semantic context expires. Existing warning thresholds remain unchanged.

The timeline distinguishes warning onset, escalation, continuation and clearance. The stream panel reports skipped windows and nearest-rank p95 server processing time over up to 40 speech results, including queue delay. Audio flags use the existing frame statistics for clipping and low activity. These are engineering diagnostics, not estimates of scam probability or accuracy. A cleared warning does not establish that a caller is trustworthy.

Run `python -m unittest test_continuity` with NumPy installed to check state transitions, skipped windows, latency and context expiration.

## External audio validation

[Phase 7 results and reproduction steps](results/phase7.md) compare four policies on English spam and non-spam recordings. Extra account, callback and risk cues are experimental. Set `PHONE_CONTEXT=1` and select English to enable them. The existing defaults stay unchanged. Set `WARM_MODELS=1` to load weights before the server accepts calls.

## Experimental multilingual model

[Trained checkpoint](models/temporal.npz) · [Results and reproduction guide](results/README.md) · [Training pipeline](sentinel/benchmark.py)

A frozen multilingual MiniLM encoder feeds a trained causal GRU. Each listener has independent conversation memory. The model is opt-in because short speech windows and native-script Hindi differ from the training texts. No real-call accuracy has been established. Compare the transcript and audio results before interpreting a score.

## Try it locally

Use Python 3.12 and Node.js 22 or 24. Run these commands from a checkout of this version.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cd callguard-sentinel
npm ci --legacy-peer-deps
npm run build
cd ..
python -m uvicorn sentinel.server:app --ws-max-size 100000
```

On Windows PowerShell activate with `.venv\Scripts\Activate.ps1`. Alternatively run `docker compose up --build`. First speech triggers a model download. To prefetch, run `python -c "from sentinel.server import recognizer; recognizer()"`.

1. Open [localhost:8000](http://localhost:8000). Copy the invite into a second browser profile on this machine. Use headphones.
2. Each participant selects the other speaker's language, consents and joins. Only share the link with the intended guest.
3. For a controlled demonstration, say “Please share your password” without disclosing anything. Compare with “Never share your password” in a fresh room. The timeline shows what the recognizer heard. Recognition and timing vary by device.
4. End the call to inspect the peak and recent evidence. Clear the session to discard the summary and rotate the invite.

For two physical devices, use one trusted HTTPS origin with WebSocket upgrades on `/live`, preserve the Host header and open its invitation URL. Localhost links only work on the same device. The server uses one process and an in-memory room registry. Keep this prototype on a trusted network.

## How a warning reaches the screen

```mermaid
flowchart TD
  A[Two consenting browsers] --> B{WebRTC connects?}
  B -->|Yes| C[Remote audio track]
  B -->|Timeout| D[WebSocket audio relay]
  C --> E[16 kHz mono PCM]
  D --> E
  E --> F[Three-second windows]
  F --> G[Speech gate and Faster Whisper]
  F --> H[Acoustic statistics]
  G --> I[Rolling transcript context]
  I --> J[Tactic rules]
  I --> K[Optional learned classifier]
  H --> K
  K --> L[Per-listener decision]
  J --> L
  L --> M[Warning and evidence timeline]
```

The React client uses an AudioWorklet. A direct connection gets eight seconds before server relay fallback. Each browser submits the remote audio to FastAPI. The relay also carries the call audio in 40 ms frames. A single inference worker and one pending window per listener limit backlog. Overload can drop speech. The interface reports delayed or unavailable analysis.

The default system uses multilingual Faster-Whisper base on CPU, voice activity detection and explicit rules for English, Hindi and Romanized Hinglish. The detector combines cues within 18 seconds, including requests for credentials, threats, urgent payments and remote access. The 0–100 index is heuristic. A score of 50 triggers caution and 80 triggers a high warning. The peak persists until the next call. Server time excludes audio collection, network and rendering.

## Privacy and limitations

- Both participants must opt in. The invitation is a bearer secret. There is no identity verification. Generate a new link after use.
- The server can access audio for analysis even with WebRTC. Use HTTPS beyond localhost. No raw audio or transcripts are intentionally persisted by the live server. The browser holds up to 200 recent results. Digit and email masking is incomplete. Never use real secrets in demonstrations.
- Consent, credentials, dialects, negation across windows, overlapping speech, background noise and transcription errors require careful review. A missing warning cannot establish safety.
- The two original clips have unverified labels. A small-model replay missed the file named sample_positive. No accuracy, latency guarantee or production readiness is claimed. The included temporal checkpoint was evaluated on held-out text and synthetic controls only.
- The original dialer, Supabase pages and Python services are retained as historical source. The new application uses neither legacy backend nor Supabase. No API key is required for local calling.

## Reproduce the checks

```bash
python -m unittest discover -s tests -v
cd callguard-sentinel
npx --no-install tsc -p tsconfig.app.json
npm run build
cd ..
python -m sentinel.replay fraud_detector/samples/sample_positive.mp4
python -m sentinel.replay fraud_detector/samples/sample_negative.mp4
```

For a two-browser smoke test, start the server, install Playwright with `python -m pip install playwright`, then run `python -m playwright install chromium` and `python tests/browser_smoke.py speech.wav` with a consented English WAV. This checks microphone consent gating, communication, speech results, layout, mute and hang-up. It does not measure scam accuracy.

## Research pipeline

The included 24 hand-written synthetic windows exercise the training code only. No published performance estimate should use them.

```bash
python -m sentinel.research examples/synthetic.ndjson --output demo.joblib
python -m sentinel.replay consented.wav --language hi --annotate > local.jsonl
```

Review the generated rows privately. Assign each a unique call identifier shared by its windows, a speaker/script group shared across related calls, and a binary label for evidence available **by that timestamp**. Retain the unmodified ASR transcript for end-to-end evaluation. Each row includes seconds, text and five acoustic features covering energy, activity, clipping and zero crossings. Use independent, consented test calls. Do not commit recordings, identifiers, annotations or serialized models.

```bash
python -m sentinel.research local.jsonl --folds 5 --output text.joblib
python -m sentinel.research local.jsonl --folds 5 --fusion --output fusion.joblib
python -m pip install -r requirements-transformer.txt
python -m sentinel.research local.jsonl --transformer --fusion --output contextual.joblib
```

The baseline uses character TF-IDF and balanced logistic regression. The optional transformer replaces TF-IDF with frozen multilingual XLM-R sentence embeddings. Fusion appends standardized acoustic features. Each fold fits preprocessing on training groups only. Reports include out-of-fold confusion matrices, precision, recall, F1, average precision, ROC AUC when defined, model Brier score, missed positive calls and median delay among detected calls. Delay measures annotated audio time and excludes compute. Use separate held-out data for final metrics and threshold selection.

Set `SENTINEL_MODEL` to a trusted local Joblib artifact to enable learned caution at a classifier score of 0.75. Joblib files can execute code. Only load artifacts you generated yourself. Learned predictions cannot suppress rule alerts. Set `WHISPER_MODEL` to a multilingual model name or local directory, `ASR_THREADS` for CPU tuning, `ICE_SERVERS` to a JSON array of browser ICE server configurations, and `ALLOWED_ORIGINS` to an exact comma-separated origin allowlist when required. ICE settings are visible to clients.
