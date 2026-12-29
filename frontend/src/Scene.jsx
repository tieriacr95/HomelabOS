import React from 'react';

/* The planner's landscape, seen from the homelab: a signal mast stands over the
 * same field of blue flowers. Its lamp shows whether the Fedora agent answers.
 * Colours come from style.css, so one drawing serves dawn, day, dusk and night. */

// Small deterministic generator: the meadow must not reshuffle on re-render.
function sequence(seed) {
  let n = seed;
  return () => { n = (n * 16807) % 2147483647; return n / 2147483647; };
}

const starRandom = sequence(71);
const STARS = Array.from({ length: 90 }, () => ({
  x: starRandom() * 1440, y: Math.pow(starRandom(), 1.4) * 420, r: .5 + starRandom() * 1.1, o: .35 + starRandom() * .6
}));

const fieldRandom = sequence(1907);
const FLOWERS = Array.from({ length: 150 }, () => {
  const depth = fieldRandom();
  const x = fieldRandom() * 1440;
  return { x, y: 226 + 14 * Math.sin(x / 210) + depth * 74, size: .16 + depth * .5,
    turn: fieldRandom() * 72, pale: fieldRandom() > .78 };
}).sort((a, b) => a.y - b.y);

const PETALS = [0, 72, 144, 216, 288];

function Scene({ online = null }) {
  const lamp = online == null ? '' : online ? ' on' : ' off';
  return <div className="scene" aria-hidden="true">
    <svg className="scene-stars" viewBox="0 0 1440 420" preserveAspectRatio="xMidYMin slice">
      {STARS.map((s, i) => <circle key={i} cx={s.x} cy={s.y} r={s.r} opacity={s.o}/>)}
    </svg>
    <span className="scene-orb"/>
    <svg className="scene-land" viewBox="0 0 1440 300" preserveAspectRatio="xMidYMax slice">
      <defs><g id="meadow-flower">
        {PETALS.map(a => <ellipse key={a} cx="0" cy="-7" rx="4.6" ry="7" transform={'rotate(' + a + ')'}/>)}
        <circle r="2.6" className="scene-pollen"/>
      </g></defs>
      <path className="scene-far" d="M0 196 90 158l66 24 118-74 82 52 74-28 120 60 96-40 110 46 92-62 74 34 104-72 96 66 88-30 108 60 122-44V300H0z"/>
      <path className="scene-mid" d="M0 216c120-34 230-30 350-6s240 20 370-12 250-34 380-6 230 22 340-4V300H0z"/>
      <path className="scene-mast" d="M1108 204 1120 92l12 112M1111 176h18M1114 148h12M1117 120h6M1111 176l15-28M1129 176l-15-28M1114 148l9-28M1126 148l-9-28M1120 92V76"/>
      <path className="scene-hut" d="M1144 206v-26l19-12 19 12v26zM976 204c2-14 1-24 0-32-12 3-24-3-25-13-9-5-7-19 4-21 2-13 18-19 28-11 12-6 26 2 25 14 11 5 10 20-1 23-4 9-15 11-24 7 0 10 0 20 3 33z"/>
      <path className="scene-window" d="M1158 184h10v10h-10z"/>
      <circle className={'scene-lamp' + lamp} cx="1120" cy="74" r="4"/>
      <path className="scene-near" d="M0 236c130-28 260-26 420-2s290 14 440-8 390-22 580 10V300H0z"/>
      {FLOWERS.map((f, i) => <use key={i} href="#meadow-flower" className={f.pale ? 'scene-flower pale' : 'scene-flower'}
        transform={'translate(' + f.x.toFixed(1) + ' ' + f.y.toFixed(1) + ') scale(' + f.size.toFixed(2) + ' ' + (f.size * .72).toFixed(2) + ') rotate(' + f.turn.toFixed(0) + ')'}/>)}
    </svg>
    <div className="scene-drift">{[0, 1, 2, 3, 4, 5].map(i => <i key={i}/>)}</div>
  </div>;
}

// The dashboard refreshes every 20 seconds; the drawing only follows the agent.
export default React.memo(Scene);
