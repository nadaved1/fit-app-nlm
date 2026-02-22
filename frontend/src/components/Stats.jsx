/**
 * Stats – real-time exercise metrics display.
 *
 * Props:
 *   status – latest metrics object from the WebSocket stream.
 */
export default function Stats({ status }) {
  const pushups = status?.pushup_count ?? 0;
  const pullups = status?.pullup_count ?? 0;
  const plankSec = status?.plank_elapsed_seconds ?? 0;
  const stateLabel = status?.state_label ?? 'idle';

  return (
    <section className="stats-grid">
      <div className="stat card">
        <h3>Push-ups</h3>
        <p>{pushups}</p>
      </div>
      <div className="stat card">
        <h3>Pull-ups</h3>
        <p>{pullups}</p>
      </div>
      <div className="stat card">
        <h3>Plank Time</h3>
        <p>{formatSeconds(plankSec)}</p>
      </div>
      <div className="stat card">
        <h3>State</h3>
        <p className="state-text">{stateLabel}</p>
      </div>
    </section>
  );
}

function formatSeconds(seconds) {
  const total = Math.max(0, Math.floor(seconds));
  const m = Math.floor(total / 60)
    .toString()
    .padStart(2, '0');
  const s = (total % 60).toString().padStart(2, '0');
  return `${m}:${s}`;
}
