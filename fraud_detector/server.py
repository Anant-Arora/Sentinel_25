import os
import uuid
import asyncio
from typing import List, Dict, Any, Optional

from fastapi import (
    FastAPI,
    UploadFile,
    File,
    WebSocket,
    WebSocketDisconnect,
    HTTPException,
    Body,
)
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import aiofiles

# --- Import Your Existing Fraud Detection Components ---
from audio_ingestion.audio_ingester import AudioIngester
from analyzer.word_analyzer.transcriber import Transcriber
from analyzer.word_analyzer.text_feature_extractor import TextFeatureExtractor
from fusion_and_decision.master_model import MasterModel
from fusion_and_decision.llm_verifier import LLMVerifier

# --- 1. Initialize FastAPI and Load Models ONCE on Startup ---
app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

UPLOADS_DIR = "uploads"
os.makedirs(UPLOADS_DIR, exist_ok=True)

print("Initializing AI models... This may take a moment.")
# Use "base" for faster analysis (~2-3x); use "small" for higher accuracy if needed
TRANSCRIBER = Transcriber(model_size="base")
TEXT_EXTRACTOR = TextFeatureExtractor()
INITIAL_MODEL = MasterModel()
LLM_VERIFIER = LLMVerifier()
print("AI models loaded and ready.")


class AnalyzeAudioRequest(BaseModel):
    """
    Optional JSON body model for /analyze_audio when providing a local file path
    instead of uploading a file.
    """

    file_path: str


class AlertConnectionManager:
    """
    Manages WebSocket connections for real-time fraud alerts.
    """

    def __init__(self) -> None:
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: Dict[str, Any]) -> None:
        """
        Broadcast a JSON message to all connected clients.
        """
        disconnected: List[WebSocket] = []
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except WebSocketDisconnect:
                disconnected.append(connection)
            except Exception as e:
                print(f"Error sending alert to client: {e}")
                disconnected.append(connection)

        for conn in disconnected:
            self.disconnect(conn)


alert_manager = AlertConnectionManager()


# --- 2. OPTIMIZED Core Analysis Function (for /analyze/fast/) ---
def _run_analysis_sync(file_path: str) -> dict:
    """
    Synchronous pipeline: transcription + text features + ML + optional LLM.
    Run this in a thread pool so the async server stays responsive.
    """
    if not os.path.exists(file_path) or os.path.getsize(file_path) < 1024:
        raise ValueError("Uploaded file is empty or invalid.")

    print("Starting transcription...")
    English_Fraud_Prompt = "bank, account, OTP, one-time password, transaction, credit card, debit card, CVV, security, verify, reverse, payment, fraud, alert, KYC, customer support, computer, virus."

    transcription_result = TRANSCRIBER.translate_entire_file(
        file_path, initial_prompt=English_Fraud_Prompt
    )

    if not transcription_result or not transcription_result["full_text"].strip():
        return {"status": "error", "message": "No speech could be transcribed from the audio."}

    full_english_transcription = transcription_result["full_text"]
    print("Transcription complete.")

    textual_features = TEXT_EXTRACTOR.extract_features(full_english_transcription)
    preliminary_result = INITIAL_MODEL.predict(textual_features, {})
    preliminary_score = preliminary_result["fraud_score"]

    final_result = preliminary_result.copy()
    # Only call LLM when score is high (0.5+) to keep most requests fast
    LLM_VERIFICATION_THRESHOLD = 0.5

    if preliminary_score >= LLM_VERIFICATION_THRESHOLD:
        print("Preliminary score is high, escalating to LLM...")
        llm_response = LLM_VERIFIER.verify(full_english_transcription, textual_features)
        if llm_response and "probability" in llm_response:
            final_result.update({
                "fraud_score": llm_response["probability"],
                "explanation": llm_response["reasoning"],
                "confidence": "high" if llm_response["probability"] > 0.7 else "medium",
                "is_fraud": llm_response["probability"] >= 0.5,
            })
            print("LLM verification complete.")
        else:
            print("LLM verification failed.")

    final_result["full_transcription"] = full_english_transcription
    return final_result


async def perform_full_analysis_optimized(file_path: str) -> dict:
    """
    Runs the fraud detection pipeline in a thread pool so the event loop
    is not blocked. Uses faster Whisper "base" model and skips LLM unless needed.
    """
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _run_analysis_sync, file_path)


def classify_risk_level(score: float) -> str:
    """
    Map fraud_score to human-readable risk level using agreed thresholds.

    > 0.35  -> HIGH RISK  (FRAUD)
    0.25-0.35 -> MEDIUM RISK (SUSPICIOUS)
    < 0.25  -> SAFE
    """
    if score > 0.35:
        return "HIGH"
    if score >= 0.25:
        return "MEDIUM"
    return "SAFE"


async def maybe_broadcast_alert(
    fraud_score: float,
    is_fraud: bool,
    explanation: str,
    phone_number: Optional[str] = None,
) -> None:
    """
    If the fraud_score indicates risk, broadcast a fraud_alert event to all
    connected WebSocket clients.
    """
    risk_level = classify_risk_level(fraud_score)
    if risk_level == "SAFE":
        return

    event: Dict[str, Any] = {
        "type": "fraud_alert",
        "fraud_score": fraud_score,
        "is_fraud": is_fraud,
        "risk_level": risk_level,
        "explanation": explanation,
        "phone_number": phone_number,
    }
    await alert_manager.broadcast(event)


# --- 3. WebSocket Connection Manager and Pipeline (for job-specific real-time updates) ---
class ConnectionManager:
    def __init__(self):
        self.active_connections: dict[str, WebSocket] = {}

    async def connect(self, job_id: str, websocket: WebSocket):
        await websocket.accept()
        self.active_connections[job_id] = websocket

    def disconnect(self, job_id: str):
        if job_id in self.active_connections:
            del self.active_connections[job_id]

    async def send_json(self, job_id: str, data: dict):
        if job_id in self.active_connections:
            try:
                await self.active_connections[job_id].send_json(data)
            except (WebSocketDisconnect, ConnectionResetError):
                print(f"Client for job {job_id} disconnected before message could be sent.")
                self.disconnect(job_id)

manager = ConnectionManager()

async def run_fraud_analysis_with_updates(job_id: str, file_path: str):
    """
    The original, detailed analysis pipeline that sends step-by-step updates
    over a WebSocket connection.
    """
    try:
        await asyncio.sleep(0.5)
        if not os.path.exists(file_path) or os.path.getsize(file_path) == 0:
            await manager.send_json(job_id, {"status": "error", "message": "Uploaded file is empty."})
            return

        await manager.send_json(job_id, {"status": "initializing", "message": "File received. Starting analysis..."})
        audio_ingester = AudioIngester(file_path)
        audio_chunks = audio_ingester.get_audio_chunks()
        total_chunks = len(audio_chunks)
        await manager.send_json(job_id, {"status": "transcribing", "message": f"Found {total_chunks} speech chunks."})
        
        full_english_transcription = ""
        for i, chunk in enumerate(audio_chunks):
            english_text = TRANSCRIBER.transcribe_and_translate_chunk(chunk)
            if english_text:
                full_english_transcription += english_text + " "
                await manager.send_json(job_id, {"status": "progress", "step": "transcription", "chunk_number": i + 1, "total_chunks": total_chunks, "text": english_text})

        await manager.send_json(job_id, {"status": "analyzing", "message": "Transcription complete. Analyzing text..."})
        textual_features = TEXT_EXTRACTOR.extract_features(full_english_transcription)
        preliminary_result = INITIAL_MODEL.predict(textual_features, {})
        preliminary_score = preliminary_result['fraud_score']
        await manager.send_json(job_id, {"status": "analyzing", "step": "preliminary_analysis", "message": f"Preliminary score: {preliminary_score:.2f}", "data": preliminary_result})

        final_result = preliminary_result
        LLM_VERIFICATION_THRESHOLD = 0.4
        if preliminary_score >= LLM_VERIFICATION_THRESHOLD:
            await manager.send_json(job_id, {"status": "verifying", "message": "Escalating to local LLM..."})
            llm_response = LLM_VERIFIER.verify(full_english_transcription, textual_features)
            if llm_response and 'probability' in llm_response:
                final_result.update({'fraud_score': llm_response['probability'], 'explanation': llm_response['reasoning'], 'confidence': 'high' if llm_response['probability'] > 0.7 else 'medium', 'is_fraud': llm_response['probability'] >= 0.5})
                await manager.send_json(job_id, {"status": "verifying", "message": "LLM verification complete."})
            else:
                await manager.send_json(job_id, {"status": "error", "message": "LLM verification failed."})

        await manager.send_json(job_id, {"status": "complete", "result": final_result})

    except Exception as e:
        await manager.send_json(job_id, {"status": "error", "message": str(e)})
    finally:
        if os.path.exists(file_path):
            os.remove(file_path)
            print(f"Cleaned up WebSocket job file for job {job_id}.")


# --- 4. API ENDPOINTS ---

# --- Flask-compatible endpoint: /analyze_audio ---
@app.post("/analyze_audio")
async def analyze_audio(
    file: UploadFile | None = File(default=None),
    body: AnalyzeAudioRequest | None = Body(default=None),
):
    """
    Dedicated endpoint that matches the original Flask API's behavior:

    - Accepts either:
      * an uploaded audio file (multipart/form-data, field name: file), OR
      * a JSON body with {"file_path": "<path/to/audio>"}.
    - Runs the ML fraud detection pipeline.
    - Returns: fraud_score, is_fraud, risk_level, explanation.
    """
    temp_path: Optional[str] = None

    try:
        if file is not None:
            # Save uploaded file to a temporary location
            job_id = str(uuid.uuid4())
            temp_path = os.path.join(UPLOADS_DIR, f"{job_id}_{file.filename}")
            async with aiofiles.open(temp_path, "wb") as out_file:
                content = await file.read()
                await out_file.write(content)
            audio_path = temp_path
        elif body is not None and body.file_path:
            audio_path = body.file_path
        else:
            raise HTTPException(
                status_code=400,
                detail="Either an audio file upload or a JSON body with file_path is required.",
            )

        # Run the existing optimized analysis
        result = await perform_full_analysis_optimized(audio_path)

        fraud_score = float(result.get("fraud_score", 0.0))
        is_fraud = bool(result.get("is_fraud", fraud_score > 0.35))
        explanation = result.get("explanation") or "No explanation provided."
        risk_level = classify_risk_level(fraud_score)

        response = {
            "fraud_score": fraud_score,
            "is_fraud": is_fraud,
            "risk_level": risk_level,
            "explanation": explanation,
        }

        # Push alert to all WebSocket clients if risk is MEDIUM or HIGH
        await maybe_broadcast_alert(
            fraud_score=fraud_score,
            is_fraud=is_fraud,
            explanation=explanation,
            phone_number=None,
        )

        return JSONResponse(content=response)

    except HTTPException:
        raise
    except Exception as e:
        print(f"/analyze_audio failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        # Clean up temporary file if we created one
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass


# --- NEW: High-performance endpoint for a single, final result ---
@app.post("/analyze/fast/")
async def analyze_full_call_fast(file: UploadFile = File(...)):
    """
    Accepts an audio file, runs the OPTIMIZED full analysis pipeline, and returns
    a single JSON object with the final result. Prioritizes speed.
    """
    job_id = str(uuid.uuid4())
    file_path = os.path.join(UPLOADS_DIR, f"{job_id}.tmp") # Use a temporary, generic name

    try:
        async with aiofiles.open(file_path, 'wb') as out_file:
            content = await file.read()
            await out_file.write(content)
        
        result = await perform_full_analysis_optimized(file_path)
        return result

    except Exception as e:
        print(f"Fast analysis job {job_id} failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    
    finally:
        if os.path.exists(file_path):
            os.remove(file_path)
            print(f"Cleaned up temporary file for fast analysis job {job_id}.")


# --- Existing Endpoints for Real-Time WebSocket Updates ---
@app.post("/analyze/")
async def create_realtime_analysis_job(file: UploadFile = File(...)):
    """
    Accepts a file and returns a job_id for a real-time analysis
    session via WebSocket.
    """
    job_id = str(uuid.uuid4())
    file_path = os.path.join(UPLOADS_DIR, f"{job_id}_{file.filename}")
    async with aiofiles.open(file_path, 'wb') as out_file:
        content = await file.read()
        await out_file.write(content)
    return {"job_id": job_id}


@app.websocket("/ws/status/{job_id}")
async def websocket_status_endpoint(websocket: WebSocket, job_id: str):
    """

    Handles the WebSocket connection for a real-time analysis job.
    """
    await manager.connect(job_id, websocket)
    
    file_path = None
    for _ in range(5): # Retry finding the file to give it time to save
        for f in os.listdir(UPLOADS_DIR):
            if f.startswith(job_id):
                file_path = os.path.join(UPLOADS_DIR, f)
                break
        if file_path: break
        await asyncio.sleep(0.1)

    if not file_path:
        await manager.send_json(job_id, {"status": "error", "message": "File for job ID not found."})
        manager.disconnect(job_id)
        return

    try:
        asyncio.create_task(run_fraud_analysis_with_updates(job_id, file_path))
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        print(f"Client for job {job_id} disconnected.")
        manager.disconnect(job_id)


@app.websocket("/ws/alerts")
async def websocket_alerts(websocket: WebSocket):
    """
    WebSocket endpoint for real-time fraud_alert events.

    Frontend clients should connect to:
      ws://<host>:<port>/ws/alerts
    and will receive JSON messages whenever a fraud or suspicious call is detected.
    """
    await alert_manager.connect(websocket)
    try:
        # Keep the connection open; we don't expect messages from the client.
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        alert_manager.disconnect(websocket)
    except Exception as e:
        print(f"Alerts WebSocket error: {e}")
        alert_manager.disconnect(websocket)