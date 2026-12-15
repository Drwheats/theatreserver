import React, { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import '@fontsource/rye/latin-400.css';
import '@fontsource/old-standard-tt/latin-400.css';
import '@fontsource/old-standard-tt/latin-700.css';
import './style.css';
import { Street } from './Street.jsx';
import { Saloon } from './Saloon.jsx';
import { Rankings } from './Rankings.jsx';

const lobby = { type: 'lobby' };

function Paper({ source, title, children, close }) {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog.showModal();
    return () => {
      dialog.close();
    };
  }, []);
  return (
    <dialog
      className="paper"
      ref={ref}
      aria-labelledby="paper-title"
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
    >
      <div className="paper-sheet">
        <p className="letterhead">{source}</p>
        <h2 id="paper-title">{title}</h2>
        <div className="paper-body">{children}</div>
        <button className="return" onClick={close}>
          Back to Main Street
        </button>
      </div>
    </dialog>
  );
}

function App() {
  const [game, setGame] = useState(lobby);
  const [inside, setInside] = useState(false);
  const [paper, setPaper] = useState('');
  const [profile, setProfile] = useState('');
  const [name, setName] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [sound, setSound] = useState(
    () => localStorage.getItem('qd-sound') !== 'off',
  );
  const street = useRef(null),
    socket = useRef(null),
    audio = useRef(null),
    soundOn = useRef(sound);
  const attempt = useRef(0);
  useEffect(() => {
    const abort = new AbortController();
    fetch('/api/player', { signal: abort.signal })
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (data?.name) setProfile(data.name);
      })
      .catch(() => {});
    return () => {
      abort.abort();
      socket.current?.close();
      audio.current?.close();
    };
  }, []);

  function wakeAudio() {
    if (!window.AudioContext || !soundOn.current) return;
    audio.current ||= new AudioContext();
    if (audio.current.state !== 'running')
      audio.current.resume().catch(() => {});
  }
  function chime() {
    const ctx = audio.current;
    if (!ctx || !soundOn.current) return;
    for (const [hz, delay, strength] of [
      [880, 0, 0.075],
      [1320, 0.055, 0.035],
    ]) {
      const osc = ctx.createOscillator(),
        gain = ctx.createGain();
      const t = ctx.currentTime + delay;
      osc.frequency.value = hz;
      gain.gain.setValueAtTime(0.0001, t);
      gain.gain.exponentialRampToValueAtTime(strength, t + 0.008);
      gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.29);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(t);
      osc.stop(t + 0.3);
      osc.onended = () => {
        osc.disconnect();
        gain.disconnect();
      };
    }
  }
  function toggleSound() {
    soundOn.current = !soundOn.current;
    setSound(soundOn.current);
    localStorage.setItem('qd-sound', soundOn.current ? 'on' : 'off');
    wakeAudio();
  }
  function closeSocket() {
    const old = socket.current;
    socket.current = null;
    old?.close();
  }
  function leave() {
    attempt.current++;
    closeSocket();
    setBusy(false);
    setPaper('');
    setError('');
    setGame(lobby);
    setInside(false);
    street.current.travel('home');
  }
  function fail(message) {
    setBusy(false);
    setGame(lobby);
    setInside(true);
    setPaper('name');
    setError(message);
  }
  function send(message) {
    if (socket.current?.readyState === WebSocket.OPEN)
      socket.current.send(JSON.stringify(message));
  }
  async function enter(e) {
    e?.preventDefault();
    if (busy) return;
    wakeAudio();
    const pending = ++attempt.current;
    closeSocket();
    setBusy(true);
    setError('');
    try {
      const response = await fetch('/api/player', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: profile || name.trim() }),
      });
      if (!response.ok)
        throw Error(
          response.status < 500
            ? await response.text()
            : 'The saloon is unavailable. Try again shortly.',
        );
      const player = await response.json();
      if (pending !== attempt.current) return;
      setProfile(player.name);
      const sock = new WebSocket(
        (location.protocol === 'https:' ? 'wss://' : 'ws://') +
          location.host +
          '/ws',
      );
      socket.current = sock;
      sock.onmessage = (event) => {
        if (socket.current !== sock) return;
        const data = JSON.parse(event.data);
        if (data.type === 'error') {
          closeSocket();
          fail(data.message);
          return;
        }
        if (data.type === 'queued') {
          setGame(data);
          setPaper('');
          setInside(true);
          setBusy(false);
        }
        if (data.type === 'draw') {
          setGame(data);
          chime();
        }
        if (data.type === 'result') {
          closeSocket();
          setGame(data);
          setInside(false);
          street.current.travel('rank', () => setPaper('result'));
        }
        if (data.type === 'expired') {
          closeSocket();
          setGame(data);
          setPaper('expired');
        }
      };
      sock.onclose = () => {
        if (socket.current !== sock) return;
        socket.current = null;
        fail('Connection lost. Sign in again to rejoin the queue.');
      };
    } catch (err) {
      if (pending === attempt.current)
        fail(
          err instanceof TypeError
            ? 'Could not reach the saloon. Please retry.'
            : err.message,
        );
    }
  }
  function visit(place) {
    if (game.type === 'result') return;
    setError('');
    if (place === 'saloon') {
      setInside(true);
      setPaper('name');
    } else setPaper(place);
  }
  const bookProps = { close: leave };
  return (
    <main
      className="frontier"
      onPointerDownCapture={wakeAudio}
      onKeyDownCapture={wakeAudio}
    >
      <Street
        ref={street}
        hidden={inside}
        locked={game.type === 'result'}
        onVisit={visit}
      />
      {inside && (
        <Saloon
          game={game}
          move={(x, z) => send({ type: 'move', x, z })}
          shoot={(x, y) =>
            send({ type: 'shoot', round: game.round, cue: game.cue, x, y })
          }
          leave={leave}
          sound={sound}
          toggleSound={toggleSound}
        />
      )}
      {paper === 'name' && (
        <Paper {...bookProps} source="Dustfall Saloon" title="Guest register">
          <p>
            Sign in for a duel. When the bell rings, click the cowboy who
            appears.
          </p>
          <form onSubmit={enter}>
            <label htmlFor="player">Name of duelist</label>
            <input
              id="player"
              autoFocus
              value={profile || name}
              readOnly={Boolean(profile)}
              onChange={(e) => setName(e.target.value)}
              aria-describedby="name-help"
              pattern="[A-Za-z0-9_\-]{2,18}"
              minLength={2}
              maxLength={18}
              required
              autoComplete="off"
              placeholder="Sign your name"
            />
            <small id="name-help">
              {profile
                ? 'Your name is on the register.'
                : '2–18 letters, numbers, hyphens or underscores.'}
            </small>
            {error && <p role="alert">{error}</p>}
            <button className="ink-button" disabled={busy}>
              {busy ? 'Signing in…' : 'Join the queue'}
            </button>
          </form>
        </Paper>
      )}
      {paper === 'expired' && (
        <Paper {...bookProps} source="Dustfall Saloon" title="Quiet evening">
          <p>No rival rode in within two minutes.</p>
          <button className="ink-button" onClick={enter} disabled={busy}>
            Wait for another duel
          </button>
        </Paper>
      )}
      {(paper === 'rank' || paper === 'result') && (
        <Paper
          {...bookProps}
          source="Dustfall Sheriff’s Office"
          title={
            paper === 'rank'
              ? 'Leaderboard'
              : game.winner
                ? game.won
                  ? 'You won'
                  : 'Outdrawn'
                : 'Round drawn'
          }
        >
          {paper === 'result' && (
            <div className="verdict">
              <p>
                {game.winner ? (
                  <>
                    <strong>{game.winner}</strong> won the duel.
                  </>
                ) : (
                  'Neither duelist landed a hit.'
                )}{' '}
                Your opponent was <strong>{game.opponent}</strong>.
              </p>
              {game.reason === 'hit' && <p>Winning shot · {game.ms} ms</p>}
              {game.reason === 'forfeit' && <p>Your rival left the saloon.</p>}
              {!game.saved && (
                <p role="alert">This round could not be saved.</p>
              )}
              <h3>Leaderboard</h3>
            </div>
          )}
          <Rankings />
          {paper === 'result' && (
            <button
              className="ink-button"
              onClick={() => {
                setGame(lobby);
                setPaper('');
                street.current.travel('saloon', () => {
                  setInside(true);
                  setPaper('name');
                });
              }}
            >
              Duel again
            </button>
          )}
        </Paper>
      )}
      {paper === 'merch' && (
        <Paper
          {...bookProps}
          source="Dustfall General Store"
          title="Merch store"
        >
          <p>The shopkeeper is away. Merchandise is coming soon.</p>
        </Paper>
      )}
      {paper === 'github' && (
        <Paper {...bookProps} source="Dustfall Telegraph Office" title="GitHub">
          <p>Find Drwheats on GitHub.</p>
          <a
            className="ink-button"
            href="https://github.com/Drwheats"
            target="_blank"
            rel="noreferrer"
          >
            Visit GitHub
          </a>
        </Paper>
      )}
    </main>
  );
}

createRoot(document.getElementById('root')).render(<App />);
