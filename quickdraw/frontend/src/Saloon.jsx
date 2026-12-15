import React, { useLayoutEffect, useRef } from 'react';

const directions = new Set(['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown']);
const clamp = (n) => Math.min(1, Math.max(-1, n));

export function Saloon({ game, move, shoot, leave, sound, toggleSound }) {
  const room = useRef(null);
  const travel = useRef(null);
  const moveRef = useRef(move);
  moveRef.current = move;
  const queued = game.type === 'queued';
  const live = game.type === 'draw';
  useLayoutEffect(() => {
    let x = game.position?.x ?? 0,
      z = game.position?.z ?? -0.65;
    const keys = new Set();
    const motion = { touchX: 0, touchZ: 0, pointer: null };
    travel.current = motion;
    let frame = 0,
      previous = 0,
      lastSent = 0,
      dirty = false;
    function paint() {
      const style = room.current.style;
      style.setProperty('--side', -x * 6 + '%');
      style.setProperty('--depth', (1.09 + (z + 1) * 0.095).toFixed(4));
      style.setProperty('--lift', z * 2.3 + '%');
    }
    paint();
    if (!queued) return;
    function step(now) {
      const delta = previous ? Math.min((now - previous) / 1000, 0.05) : 0;
      previous = now;
      const dx =
        Number(keys.has('ArrowRight')) -
        Number(keys.has('ArrowLeft')) +
        motion.touchX;
      const dz =
        Number(keys.has('ArrowUp')) -
        Number(keys.has('ArrowDown')) +
        motion.touchZ;
      const length = Math.max(1, Math.hypot(dx, dz));
      const nextX = clamp(x + (dx / length) * delta * 0.9),
        nextZ = clamp(z + (dz / length) * delta * 0.85);
      if (x !== nextX || z !== nextZ) {
        x = nextX;
        z = nextZ;
        dirty = true;
        paint();
      }
      if (dirty && now - lastSent >= 100) {
        moveRef.current(x, z);
        dirty = false;
        lastSent = now;
      }
      frame = requestAnimationFrame(step);
    }
    const keydown = (e) => {
      if (directions.has(e.key)) {
        e.preventDefault();
        keys.add(e.key);
      }
    };
    const keyup = (e) => {
      if (directions.has(e.key)) {
        e.preventDefault();
        keys.delete(e.key);
      }
    };
    const reset = () => {
      keys.clear();
      motion.touchX = motion.touchZ = 0;
      motion.pointer = null;
    };
    frame = requestAnimationFrame(step);
    window.addEventListener('keydown', keydown);
    window.addEventListener('keyup', keyup);
    window.addEventListener('blur', reset);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener('keydown', keydown);
      window.removeEventListener('keyup', keyup);
      window.removeEventListener('blur', reset);
    };
  }, [queued, game.position]);

  const box = live ? game.target : null;
  function release() {
    const m = travel.current;
    if (m) {
      m.pointer = null;
      m.touchX = m.touchZ = 0;
    }
  }
  return (
    <section
      className={'saloon-view' + (live ? ' live' : '')}
      aria-label="First-person saloon"
      ref={room}
    >
      <div className="room-photo" />
      <div className="room-air" />
      <div
        className="floor"
        onPointerDown={(e) => {
          if (e.button !== 0) return;
          if (live) {
            const r = e.currentTarget.getBoundingClientRect();
            shoot(
              (e.clientX - r.left) / r.width,
              (e.clientY - r.top) / r.height,
            );
          }
        }}
      >
        {box && (
          <img
            className="rival"
            src="/art/saloon-rival.webp"
            alt={'Rival cowboy, ' + game.opponent}
            style={{
              left: box.x * 100 + '%',
              top: box.y * 100 + '%',
              width: box.w * 100 + '%',
              height: box.h * 100 + '%',
            }}
            draggable={false}
          />
        )}
      </div>
      {queued && (
        <>
          <div
            className="walking-area"
            aria-label="Drag to move"
            onPointerDown={(e) => {
              const m = travel.current;
              e.currentTarget.setPointerCapture(e.pointerId);
              m.pointer = e.pointerId;
              m.startX = e.clientX;
              m.startY = e.clientY;
            }}
            onPointerMove={(e) => {
              const m = travel.current;
              if (m.pointer !== e.pointerId) return;
              m.touchX = clamp((e.clientX - m.startX) / 64);
              m.touchZ = clamp((m.startY - e.clientY) / 64);
            }}
            onPointerUp={release}
            onLostPointerCapture={release}
            onPointerCancel={release}
          />
          <div className="room-controls">
            <button onClick={leave}>Back to street</button>
            <button aria-pressed={sound} onClick={toggleSound}>
              Bell {sound ? 'on' : 'off'}
            </button>
          </div>
          <p className="whisper" role="status">
            Waiting for a rival <span>·</span>{' '}
            <span className="key-hint">Arrow keys to move</span>
            <span className="touch-hint">Drag to move</span>
          </p>
        </>
      )}
      {live && (
        <span className="sr-only" role="status">
          {game.opponent} appeared. Click the rival cowboy.
        </span>
      )}
    </section>
  );
}
