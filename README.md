# Fit-App NLM

Real-time fitness tracking app using **Hailo pose estimation**, **FastAPI** (with WebSockets), and a **React** frontend.

## Pre-requisites
- activate hailo-apps (`venv-hailo-apps`)
- `cd backend && pip install -r requirements.txt`

## Features

- **Push-up counter** – tracks elbow angles to count full reps
- **Pull-up counter** – detects chin-above-wrist position for rep counting
- **Plank timer** – monitors shoulder-hip-ankle alignment and accumulates hold time
- **WebSocket streaming** – low-latency binary JPEG frames + JSON metrics over a single WS connection
- **Skeleton overlay toggle** – show/hide pose lines from the UI

## Directory Structure

```
fit-app-nlm/
├── backend/
│   ├── main.py              # FastAPI + WebSocket server
│   ├── tracker.py           # Exercise logic (push-ups, pull-ups, plank)
│   ├── hailo_pipeline.py    # Hailo GStreamer pose-estimation integration
│   └── requirements.txt     # Python dependencies
├── frontend/
│   ├── package.json
│   ├── vite.config.js
│   ├── index.html
│   └── src/
│       ├── main.jsx
│       ├── App.jsx           # Main component with session controls
│       ├── styles.css
│       └── components/
│           ├── VideoFeed.jsx # WebSocket video consumer + connection mgmt
│           └── Stats.jsx     # Real-time exercise metrics display
├── config/
│   └── app_settings.json    # Default settings (camera, resolution, etc.)
├── run_backend.sh           # Launches the backend with Hailo env
└── run_frontend.sh          # Launches the Vite dev server
```

## Quick Start

### 1. Backend

```bash
chmod +x run_backend.sh
./run_backend.sh
```

This sources the hailo-apps environment, activates the venv, and starts the FastAPI server on `http://0.0.0.0:8000`.

### 2. Frontend

In a separate terminal:

```bash
chmod +x run_frontend.sh
./run_frontend.sh
```

Opens the React dev server on `http://localhost:5173`.

### 3. Use

1. Open `http://<device-ip>:5173` in your browser.
2. Select an exercise (Push-ups / Pull-ups / Plank).
3. Choose Camera or Video File input.
4. Click **Start** – the WebSocket connects and streams live video + metrics.
5. Use the **Overlay** button to toggle skeleton visualization.

## API Reference

| Endpoint | Method | Description |
|---|---|---|
| `/api/health` | GET | Liveness check |
| `/api/status` | GET | Current session metrics (JSON) |
| `/api/sources/default-file` | GET | Auto-detect a `.mp4` in project root |
| `/api/session/start` | POST | Start exercise session |
| `/api/session/stop` | POST | Stop running session |
| `/api/session/overlay` | POST | Toggle skeleton overlay |
| `/ws/stream` | WS | Binary JPEG frames + JSON metrics stream |

## Environment

Requires:
- Hailo-8/8L/10H device with `hailort` and `hailo-tappas-core` installed
- Python 3.10+ with the hailo-apps venv
- Node.js 18+ for the frontend
