import React, { useEffect, useState } from 'react';

export function Rankings() {
  const [rows, setRows] = useState(null);
  const [attempt, retry] = useState(0);
  const [error, setError] = useState(false);
  useEffect(() => {
    const abort = new AbortController();
    setError(false);
    setRows(null);
    fetch('/api/leaderboard', { signal: abort.signal })
      .then(async (r) => {
        if (!r.ok) throw Error();
        const data = await r.json();
        setRows(data.players);
      })
      .catch(() => {
        if (!abort.signal.aborted) setError(true);
      });
    return () => abort.abort();
  }, [attempt]);
  if (error)
    return (
      <p role="alert">
        Rankings are unavailable.{' '}
        <button className="text-button" onClick={() => retry(attempt + 1)}>
          Retry
        </button>
      </p>
    );
  if (!rows) return <p role="status">Loading standings…</p>;
  if (!rows.length)
    return (
      <div className="empty">
        <h3>No ranked duels yet</h3>
        <p>Win a duel to claim the first spot.</p>
      </div>
    );
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Rank</th>
            <th>Player</th>
            <th>Wins</th>
            <th>K / D / A</th>
            <th>Avg. shot</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={r.name}>
              <td>{String(i + 1).padStart(2, '0')}</td>
              <td>{r.name}</td>
              <td>{r.wins}</td>
              <td>
                {r.kills} / {r.deaths} / {r.assists}
              </td>
              <td>{r.avg_ms == null ? '—' : r.avg_ms + ' ms'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
