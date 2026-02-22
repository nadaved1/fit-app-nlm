import { useEffect, useRef, useState, useCallback } from 'react';

const WS_URL = import.meta.env.VITE_WS_URL ?? 'ws://localhost:8000/ws/stream';

/**
 * VideoFeed – connects to the backend WebSocket, receives binary JPEG frames
 * and JSON metrics, and renders the video on an <img> element.
 *
 * Props:
 *   running      – whether a session is currently active
 *   onMetrics    – callback receiving the latest metrics JSON object
 *   overlayOn    – current overlay state (used only for display)
 */
export default function VideoFeed({ running, onMetrics }) {
  const imgRef = useRef(null);
  const wsRef = useRef(null);
  const [connected, setConnected] = useState(false);
  const blobUrlRef = useRef(null);

  const connect = useCallback(() => {
    if (wsRef.current) return;

    const ws = new WebSocket(WS_URL);
    ws.binaryType = 'blob';
    wsRef.current = ws;

    ws.addEventListener('open', () => {
      setConnected(true);
    });

    ws.addEventListener('message', (event) => {
      if (event.data instanceof Blob) {
        // Binary JPEG frame
        if (blobUrlRef.current) {
          URL.revokeObjectURL(blobUrlRef.current);
        }
        const url = URL.createObjectURL(event.data);
        blobUrlRef.current = url;
        if (imgRef.current) {
          imgRef.current.src = url;
        }
      } else {
        // JSON metrics text message
        try {
          const metrics = JSON.parse(event.data);
          onMetrics?.(metrics);
        } catch {
          // ignore parse errors
        }
      }
    });

    ws.addEventListener('close', () => {
      setConnected(false);
      wsRef.current = null;
      // Auto-reconnect after 1 second if session is still running
      if (running) {
        setTimeout(connect, 1000);
      }
    });

    ws.addEventListener('error', () => {
      ws.close();
    });
  }, [running, onMetrics]);

  // Connect when the session starts, disconnect when it stops
  useEffect(() => {
    if (running) {
      connect();
    }
    return () => {
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
      if (blobUrlRef.current) {
        URL.revokeObjectURL(blobUrlRef.current);
        blobUrlRef.current = null;
      }
    };
  }, [running, connect]);

  /** Send a command to the backend via WebSocket. */
  const sendCommand = useCallback((action) => {
    if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({ action }));
    }
  }, []);

  return (
    <div className="video-feed">
      <div className="viewer-header">
        <h2>Live Feed</h2>
        <span className={connected ? 'dot on' : 'dot'}>
          {connected ? 'Connected' : 'Disconnected'}
        </span>
      </div>
      <div className="video-wrap">
        {!connected && (
          <div className="video-placeholder">
            {running ? 'Connecting to stream...' : 'Waiting for session to start...'}
          </div>
        )}
        <img
          ref={imgRef}
          alt="Live fitness stream"
          style={{ display: connected ? 'block' : 'none' }}
        />
      </div>
    </div>
  );
}

export { WS_URL };
