import React, {
  forwardRef,
  useImperativeHandle,
  useLayoutEffect,
  useRef,
} from 'react';

const locations = [
  { name: 'saloon', label: 'Enter saloon', x: 0.838, board: 0.202 },
  { name: 'rank', label: 'Leaderboard', x: 0.086, board: 0.415 },
  { name: 'merch', label: 'Merch store', x: 0.285, board: 0.611 },
  { name: 'github', label: 'GitHub', x: 0.66, board: 0.805 },
];

export const Street = forwardRef(function Street(
  { onVisit, hidden, locked },
  ref,
) {
  const view = useRef(null),
    frame = useRef(0);
  function offset(x) {
    const el = view.current;
    return Math.max(
      0,
      Math.min(
        el.scrollWidth - el.clientWidth,
        x * el.scrollWidth - el.clientWidth / 2,
      ),
    );
  }
  function pan(x, arrive) {
    cancelAnimationFrame(frame.current);
    const el = view.current;
    const start = el.scrollLeft,
      end = offset(x);
    const begin = performance.now();
    const duration = window.matchMedia('(prefers-reduced-motion: reduce)')
      .matches
      ? 0
      : 680;
    function advance(now) {
      const t = duration ? Math.min(1, (now - begin) / duration) : 1;
      el.scrollLeft = start + (end - start) * (t * t * (3 - 2 * t));
      if (t < 1) frame.current = requestAnimationFrame(advance);
      else arrive?.();
    }
    frame.current = requestAnimationFrame(advance);
  }
  useImperativeHandle(ref, () => ({
    travel(name, arrive) {
      pan(locations.find((l) => l.name === name)?.x ?? 0.5, arrive);
    },
  }));
  useLayoutEffect(() => {
    view.current.scrollLeft = offset(0.5);
    return () => cancelAnimationFrame(frame.current);
  }, []);
  function visit(name) {
    const place = locations.find((l) => l.name === name);
    pan(place.x, () => onVisit(name));
  }
  return (
    <div
      className={'street-view' + (hidden ? ' away' : '')}
      ref={view}
      inert={hidden || locked ? true : undefined}
      aria-label="Dustfall main street"
    >
      <div
        className="street-land"
        onClick={(e) => {
          const r = e.currentTarget.getBoundingClientRect();
          pan((e.clientX - r.left) / r.width);
        }}
      >
        <div className="facades">
          <button
            className="landmark saloon-door"
            aria-label="Walk through the saloon doors"
            title="Enter the saloon"
            onClick={(e) => {
              e.stopPropagation();
              visit('saloon');
            }}
          />
          <button
            className="landmark wanted-board"
            aria-label="Read the wanted board"
            title="Read the leaderboard"
            onClick={(e) => {
              e.stopPropagation();
              visit('rank');
            }}
          />
        </div>
        <div className="town-sign">
          <small>Town of</small>
          <h1>Quickdraw</h1>
        </div>
        <nav
          className="trailpost"
          aria-label="Town signpost"
          onClick={(e) => e.stopPropagation()}
        >
          {locations.map((place) => (
            <button
              key={place.name}
              onClick={() => visit(place.name)}
              style={{ top: place.board * 100 + '%' }}
            >
              {place.label}
            </button>
          ))}
        </nav>
      </div>
    </div>
  );
});
