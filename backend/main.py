"""Fit-App NLM – FastAPI backend with WebSocket streaming.

Endpoints:
    GET  /api/health              – liveness check
    GET  /api/status              – current session metrics (JSON)
    GET  /api/sources/default-file – auto-detect a .mp4 in the project root
    POST /api/session/start       – start a new exercise session
    POST /api/session/stop        – stop the running session
    POST /api/session/overlay     – toggle skeleton overlay on/off
    WS   /ws/stream               – real-time binary JPEG frames + JSON metrics
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import threading
import time
from pathlib import Path
from typing import Generator, Literal, Optional, Set

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from hailo_pipeline import FitnessUserData, create_pipeline_app

logger = logging.getLogger("fit-app-nlm")

# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------

class StartSessionRequest(BaseModel):
    exercise: Literal["pullup", "pushup", "plank"]
    source_type: Literal["camera", "file"] = Field(default="camera")
    source: Optional[str] = None


class OverlayRequest(BaseModel):
    enabled: bool


# ---------------------------------------------------------------------------
# Session manager
# ---------------------------------------------------------------------------

class FitnessSessionManager:
    """Owns the Hailo pipeline lifecycle and exposes session state."""

    def __init__(self) -> None:
        self._thread: Optional[threading.Thread] = None
        self._app = None
        self._user_data: Optional[FitnessUserData] = None
        self._overlay_enabled: bool = True
        self._lock = threading.Lock()

    # -- input resolution helpers -------------------------------------------

    @staticmethod
    def _resolve_file_path(source: str) -> str:
        raw = Path(source).expanduser()
        if raw.is_absolute() and raw.exists() and raw.is_file():
            return str(raw)

        backend_dir = Path(__file__).resolve().parent
        app_root = backend_dir.parent

        candidates = [
            Path.cwd() / raw,
            backend_dir / raw,
            app_root / raw,
        ]
        for candidate in candidates:
            if candidate.exists() and candidate.is_file():
                return str(candidate.resolve())

        raise HTTPException(
            status_code=400,
            detail=f"Video file not found: {source}. Try an absolute path or place the file under {app_root}",
        )

    def _resolve_input_source(self, source_type: str, source: Optional[str]) -> str:
        if source_type == "camera":
            return "usb"
        if source_type == "file":
            if not source:
                raise HTTPException(status_code=400, detail="Video file path required for source_type=file")
            return self._resolve_file_path(source)
        raise HTTPException(status_code=400, detail=f"Unsupported source_type: {source_type}")

    # -- lifecycle ----------------------------------------------------------

    def start(self, exercise: str, source_type: str, source: Optional[str]) -> None:
        with self._lock:
            self.stop()

            input_source = self._resolve_input_source(source_type, source)

            try:
                app, user_data = create_pipeline_app(
                    input_source,
                    exercise,
                    overlay_enabled=self._overlay_enabled,
                )
            except SystemExit as exc:
                raise HTTPException(
                    status_code=500,
                    detail="Failed to init Hailo pipeline. Ensure environment is loaded (run_backend.sh).",
                ) from exc
            except Exception as exc:
                raise HTTPException(status_code=500, detail=f"Pipeline start failed: {exc}") from exc

            self._app = app
            self._user_data = user_data
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def _run(self) -> None:
        assert self._app is not None and self._user_data is not None
        self._user_data.set_status({"running": True})
        try:
            self._app.run_without_exit()
        finally:
            self._user_data.set_status({"running": False})

    def stop(self) -> None:
        if self._app is not None:
            self._app.shutdown_pipeline()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self._thread = None
        self._app = None
        self._user_data = None

    def set_overlay(self, enabled: bool) -> None:
        with self._lock:
            self._overlay_enabled = enabled
            if self._user_data is not None:
                self._user_data.set_status({"overlay_enabled": enabled})

    # -- state queries ------------------------------------------------------

    def status(self) -> dict:
        if self._user_data is None:
            return {
                "running": False,
                "exercise": None,
                "pushup_count": 0,
                "pullup_count": 0,
                "plank_elapsed_seconds": 0.0,
                "state_label": "idle",
                "last_update_ts": time.time(),
                "frame_count": 0,
                "overlay_enabled": self._overlay_enabled,
            }
        return self._user_data.get_status()

    @property
    def latest_frame_jpeg(self) -> Optional[bytes]:
        if self._user_data is None:
            return None
        return self._user_data.latest_frame_jpeg

    @staticmethod
    def get_default_video_source() -> Optional[str]:
        backend_dir = Path(__file__).resolve().parent
        app_root = backend_dir.parent
        preferred = app_root / "pullups.mp4"
        if preferred.exists() and preferred.is_file():
            return preferred.name
        for candidate in sorted(app_root.glob("*.mp4")):
            if candidate.is_file():
                return candidate.name
        return None


# ---------------------------------------------------------------------------
# FastAPI application
# ---------------------------------------------------------------------------

app = FastAPI(title="Fit-App NLM", version="1.0.0")
manager = FitnessSessionManager()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# -- REST endpoints ---------------------------------------------------------

@app.get("/api/health")
async def health():
    return {"ok": True}


@app.get("/api/status")
async def get_status():
    return manager.status()


@app.get("/api/sources/default-file")
async def get_default_file_source():
    return {"source": manager.get_default_video_source()}


@app.post("/api/session/start")
async def start_session(req: StartSessionRequest):
    manager.start(req.exercise, req.source_type, req.source)
    return {"ok": True}


@app.post("/api/session/stop")
async def stop_session():
    manager.stop()
    return {"ok": True}


@app.post("/api/session/overlay")
async def set_overlay(req: OverlayRequest):
    manager.set_overlay(req.enabled)
    return {"ok": True, "overlay_enabled": req.enabled}


# -- WebSocket endpoint -----------------------------------------------------

# Keep track of connected WS clients so we can broadcast
_ws_clients: Set[WebSocket] = set()


@app.websocket("/ws/stream")
async def ws_stream(ws: WebSocket):
    """Stream JPEG frames + JSON metrics to the browser over a single WebSocket.

    Protocol (server → client):
        1. Binary message  – raw JPEG bytes of the latest frame.
        2. Text message    – JSON-encoded metrics dict (immediately after the frame).
    Repeat at ~30 fps while the session is running.

    The client can send text messages to control the session:
        ``{"action": "toggle_overlay"}``
        ``{"action": "stop"}``
    """
    await ws.accept()
    _ws_clients.add(ws)
    logger.info("WebSocket client connected (%d total)", len(_ws_clients))

    # Background task: listen for client commands
    async def _listen():
        try:
            while True:
                raw = await ws.receive_text()
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                action = msg.get("action")
                if action == "toggle_overlay":
                    current = manager.status().get("overlay_enabled", True)
                    manager.set_overlay(not current)
                elif action == "stop":
                    manager.stop()
        except WebSocketDisconnect:
            pass

    listener = asyncio.create_task(_listen())

    try:
        last_frame = None
        while True:
            frame = manager.latest_frame_jpeg
            if frame is not None and frame is not last_frame:
                last_frame = frame
                # 1) binary frame
                await ws.send_bytes(frame)
                # 2) JSON metrics
                await ws.send_text(json.dumps(manager.status()))
            await asyncio.sleep(0.033)  # ~30 fps
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.exception("WebSocket error")
    finally:
        listener.cancel()
        _ws_clients.discard(ws)
        logger.info("WebSocket client disconnected (%d remain)", len(_ws_clients))
