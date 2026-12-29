import React, { useState } from 'react';
import { Moon, Sun, Sunrise } from 'lucide-react';
import { readThemeMode, saveThemeMode } from './theme.js';

const OPTIONS = [
  ['day', Sun, 'Tema de día'],
  ['night', Moon, 'Tema de noche'],
  ['auto', Sunrise, 'Cambiar según la hora'],
];

export default function ThemeSwitch() {
  const [mode, setMode] = useState(readThemeMode);
  function choose(value) {
    setMode(value);
    // The sky fills the window, so it fades instead of flashing.
    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (!still && document.startViewTransition) document.startViewTransition(() => saveThemeMode(value));
    else saveThemeMode(value);
  }
  return <div className="theme-switch" role="group" aria-label="Tema">
    {OPTIONS.map(([value, Icon, label]) => <button type="button" key={value} aria-pressed={mode === value}
      aria-label={label} title={label} onClick={() => choose(value)}><Icon size={17}/></button>)}
  </div>;
}
