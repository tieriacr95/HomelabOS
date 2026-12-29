import React from 'react';
import { createRoot } from 'react-dom/client';
import App from './App.jsx';
import '@fontsource-variable/alegreya/wght.css';
import '@fontsource-variable/albert-sans/wght.css';
import './style.css';
import { applyTheme, readThemeMode } from './theme.js';

applyTheme(readThemeMode());
setInterval(() => applyTheme(readThemeMode()), 60000);

createRoot(document.getElementById('root')).render(<App />);

// Register only on trustworthy origins. No API responses or HTML are cached.
if ('serviceWorker' in navigator && (location.protocol === 'https:' || location.hostname === 'localhost')) {
  window.addEventListener('load', () => navigator.serviceWorker.register('/sw.js').catch(() => {}));
}
