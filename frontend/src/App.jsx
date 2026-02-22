import { useCallback, useEffect, useState } from 'react';
import VideoFeed from './components/VideoFeed';
import Stats from './components/Stats';

const API_BASE = import.meta.env.VITE_API_BASE ?? 'http://localhost:8000';

const EXERCISES = [
  { value: 'pushup', label: 'Push-ups' },
  { value: 'pullup', label: 'Pull-ups' },
  { value: 'plank', label: 'Plank Timer' },
];

export default function App() {
  const [exercise, setExercise] = useState('pushup');
  const [sourceType, setSourceType] = useState('camera');
  const [source, setSource] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [overlayEnabled, setOverlayEnabled] = useState(true);
  const [status, setStatus] = useState({
    running: false,
    pushup_count: 0,
    pullup_count: 0,
    plank_elapsed_seconds: 0,
    state_label: 'idle',
    overlay_enabled: true,
  });

  // Receive metrics pushed from the WebSocket VideoFeed component
  const handleMetrics = useCallback((metrics) => {
    setStatus((prev) => ({ ...prev, ...metrics }));
    if (metrics.overlay_enabled !== undefined) {
      setOverlayEnabled(metrics.overlay_enabled);
    }
  }, []);

  // Fetch default video source on mount
  useEffect(() => {
    let mounted = true;
    (async () => {
      try {
        const res = await fetch(`${API_BASE}/api/sources/default-file`);
        if (res.ok) {
          const data = await res.json();
          if (mounted && data?.source && !source) {
            setSource(data.source);
          }
        }
      } catch {
        // ignore
      }
    })();
    return () => { mounted = false; };
  }, []);

  // Also poll /api/status as a fallback (e.g. before WS connects)
  useEffect(() => {
    const id = setInterval(async () => {
      try {
        const res = await fetch(`${API_BASE}/api/status`);
        if (res.ok) {
          const next = await res.json();
          setStatus((prev) => ({ ...prev, ...next }));
          setOverlayEnabled(next.overlay_enabled ?? true);
        }
      } catch {
        // backend not reachable yet
      }
    }, 500);
    return () => clearInterval(id);
  }, []);

  // -- actions --------------------------------------------------------------

  const onStart = async () => {
    try {
      setBusy(true);
      setError('');
      const res = await fetch(`${API_BASE}/api/session/start`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          exercise,
          source_type: sourceType,
          source: sourceType === 'camera' ? null : source,
        }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || 'Failed to start session');
      }
    } catch (e) {
      setError(e.message || 'Failed to start session');
    } finally {
      setBusy(false);
    }
  };

  const onStop = async () => {
    try {
      setBusy(true);
      setError('');
      await fetch(`${API_BASE}/api/session/stop`, { method: 'POST' });
    } catch (e) {
      setError(e.message || 'Failed to stop session');
    } finally {
      setBusy(false);
    }
  };

  const onToggleOverlay = async () => {
    try {
      setBusy(true);
      setError('');
      const next = !overlayEnabled;
      const res = await fetch(`${API_BASE}/api/session/overlay`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled: next }),
      });
      if (res.ok) setOverlayEnabled(next);
    } catch (e) {
      setError(e.message || 'Failed to toggle overlay');
    } finally {
      setBusy(false);
    }
  };

  // -- render ---------------------------------------------------------------

  return (
    <div className="page">
      <div className="header-card">
        <h1>Hailo Fit App <span className="badge">NLM</span></h1>
        <p>Real-time fitness tracking powered by Hailo pose estimation and WebSockets.</p>
      </div>

      <div className="layout">
        {/* Left panel – controls */}
        <section className="controls card">
          <h2>Session Setup</h2>

          <label>Exercise</label>
          <select value={exercise} onChange={(e) => setExercise(e.target.value)}>
            {EXERCISES.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>

          <label>Input Source</label>
          <div className="toggle-row">
            <button
              className={sourceType === 'camera' ? 'active' : ''}
              onClick={() => setSourceType('camera')}
              type="button"
            >
              Camera
            </button>
            <button
              className={sourceType === 'file' ? 'active' : ''}
              onClick={() => setSourceType('file')}
              type="button"
            >
              Video File
            </button>
          </div>

          {sourceType === 'file' && (
            <>
              <label>Video Path</label>
              <input
                placeholder="/path/to/video.mp4 or pullups.mp4"
                value={source}
                onChange={(e) => setSource(e.target.value)}
              />
            </>
          )}

          <div className="actions">
            <button className="primary" onClick={onStart} disabled={busy}>
              Start
            </button>
            <button className="ghost" onClick={onStop} disabled={busy}>
              Stop
            </button>
            <button className="ghost" onClick={onToggleOverlay} disabled={busy} type="button">
              Overlay: {overlayEnabled ? 'On' : 'Off'}
            </button>
          </div>

          {error && <p className="error">{error}</p>}
        </section>

        {/* Right panel – live video via WebSocket */}
        <section className="viewer card">
          <VideoFeed
            running={status.running}
            onMetrics={handleMetrics}
            overlayOn={overlayEnabled}
          />
        </section>
      </div>

      {/* Bottom stats bar */}
      <Stats status={status} />
    </div>
  );
}
