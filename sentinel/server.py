"""Single-worker, two-party rooms. The invitation token stays out of access logs."""

import asyncio
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path

import numpy as np
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

from .continuity import Continuity
from .detector import Detector, acoustics


def warm_models():
    # Run in the inference worker. Never reuse detector state across listeners.
    recognizer()
    model = classifier()
    if model is not None:
        Detector(model).update("Audio ready", 0, [0.0] * 5)


@asynccontextmanager
async def lifespan(_app):
    if os.getenv("WARM_MODELS") == "1":
        await asyncio.get_running_loop().run_in_executor(worker, warm_models)
    yield


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
rooms = {}
worker = ThreadPoolExecutor(max_workers=1)
MODEL = os.getenv("WHISPER_MODEL", "base")
WINDOW = 3
SIZE = WINDOW * 16000 * 2


@lru_cache(maxsize=1)
def recognizer():
    from faster_whisper import WhisperModel

    return WhisperModel(
        MODEL,
        device="cpu",
        compute_type="int8",
        cpu_threads=int(os.getenv("ASR_THREADS", "2")),
    )


@lru_cache(maxsize=1)
def classifier():
    path = os.getenv("SENTINEL_MODEL")
    if path and path.endswith(".npz"):
        from .temporal import load

        return load(path)
    if path:
        import joblib

        return joblib.load(path)


def transcribe(data, language=None):
    x = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768
    features = acoustics(x)
    if features[2] < 0.03:
        return "", "", features
    segments, info = recognizer().transcribe(
        x,
        task="transcribe",
        beam_size=1,
        vad_filter=True,
        language=language,
        temperature=0,
        max_new_tokens=64,
        condition_on_previous_text=False,
        vad_parameters={"min_silence_duration_ms": 350},
    )
    text = " ".join(s.text.strip() for s in segments if s.no_speech_prob < 0.65)
    return text, info.language, features


async def analyze(ws, queue, language):
    loop = asyncio.get_running_loop()
    phone = language == "en" and os.getenv("PHONE_CONTEXT") == "1"
    detector = Detector(phone_context=phone)
    continuity = Continuity(WINDOW)
    while True:
        second, data, received = await queue.get()
        if continuity.advance(second):
            peak = detector.peak
            detector = Detector(phone_context=phone)
            detector.peak = peak
        try:
            text, lang, audio = await loop.run_in_executor(
                worker, transcribe, data, language
            )
            event = {"type": "quiet", "time": second}
            if text:
                detector.model = await loop.run_in_executor(worker, classifier)
                result = await loop.run_in_executor(
                    worker, detector.update, text, second, audio
                )
                event = dict(type="result", language=lang, **result)
            event["ms"] = round((time.monotonic() - received) * 1000)
            if text:
                event["diagnostics"] = continuity.observe(result["score"], audio, event["ms"])
            await ws.send_json(event)
        except WebSocketDisconnect:
            return
        except Exception:  # noqa: BLE001 - isolate model errors without logging speech
            await ws.send_json({"type": "unavailable"})


@app.get("/api/config")
def config():
    return {
        "phone_context": os.getenv("PHONE_CONTEXT") == "1",
        "ice": json.loads(os.getenv("ICE_SERVERS", "[]")),
        "asr": MODEL.split("/")[-1],
        "trained": bool(os.getenv("SENTINEL_MODEL")),
        "temporal": os.getenv("SENTINEL_MODEL", "").endswith(".npz"),
    }


@app.websocket("/live")
async def live(ws: WebSocket):
    origins = os.getenv("ALLOWED_ORIGINS", "").split(",")
    if origins == [""]:
        origins = [
            scheme + ws.headers.get("host", "") for scheme in ("https://", "http://")
        ]
    if ws.headers.get("origin") not in origins:
        return await ws.close(code=1008)
    await ws.accept()
    room = None
    peers = []
    task = None
    try:
        hello = await asyncio.wait_for(ws.receive_json(), 10)
        room = hello.get("room")
        if (
            not isinstance(room, str)
            or not re.fullmatch("[a-f0-9]{48}", room)
            or hello.get("consent") is not True
        ):
            return await ws.close(code=1008)
        if room not in rooms and len(rooms) >= 32:
            return await ws.close(code=1013)
        peers = rooms.setdefault(room, [])
        if len(peers) >= 2:
            return await ws.close(code=4003)
        peers.append(ws)
        await ws.send_json({"type": "waiting"})
        if len(peers) == 2 and peers[1] is ws:
            await peers[0].send_json({"type": "offer"})
        queue = asyncio.Queue(maxsize=1)
        language = hello.get("language")
        task = asyncio.create_task(
            analyze(ws, queue, language if language in ("hi", "en") else None)
        )
        second = 0
        last = 0
        interval = time.monotonic()
        count = 0
        while True:
            message = await asyncio.wait_for(ws.receive(), 600)
            if message["type"] == "websocket.disconnect":
                break
            if time.monotonic() - interval >= 1:
                interval, count = time.monotonic(), 0
            count += 1
            if count > 100:
                return await ws.close(code=1008)
            if len(peers) != 2:
                continue
            if message.get("bytes") is not None:
                data = message["bytes"]
                other = peers[1 - peers.index(ws)]
                if len(data) == 1280 and getattr(ws.state, "relay", False):
                    await other.send_bytes(data)
                    continue
                now = time.monotonic()
                if len(data) != SIZE or now - last < 1:
                    return await ws.close(code=1008)
                last = now
                second += WINDOW
                if queue.full():
                    queue.get_nowait()
                    await ws.send_json({"type": "overload"})
                queue.put_nowait((second, data, now))
            else:
                signal = json.loads(message["text"])
                if signal.get("type") == "relay" and not getattr(
                    ws.state, "relay", False
                ):
                    for client in peers[:]:
                        client.state.relay = True
                        await client.send_json({"type": "relay"})
                elif signal.get("type") in ("description", "candidate"):
                    other = peers[1 - peers.index(ws)]
                    await other.send_json(signal)
    except (
        TimeoutError,
        WebSocketDisconnect,
        ValueError,
        AttributeError,
        RuntimeError,
    ):
        pass
    finally:
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if ws in peers:
            peers.remove(ws)
            if rooms.get(room) is peers:
                rooms.pop(room)
            for other in peers[:]:
                try:
                    await other.close(code=4001)
                except (RuntimeError, WebSocketDisconnect):
                    pass


dist = Path(__file__).resolve().parents[1] / "callguard-sentinel" / "dist"
if dist.is_dir():
    app.mount("/", StaticFiles(directory=dist, html=True))
