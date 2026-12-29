import React, { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, CircleHelp, X } from 'lucide-react';

export const fmt = new Intl.NumberFormat('es-CR', { maximumFractionDigits: 1 });
export const size = (bytes) => {
  if (bytes == null) return '—';
  if (bytes < 1024) return fmt.format(bytes) + ' B';
  const unit = ['KB', 'MB', 'GB', 'TB'];
  const i = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)) - 1, 3);
  return fmt.format(bytes / Math.pow(1024, i + 1)) + ' ' + unit[i];
};
export const pct = (n) => (n == null ? '—' : fmt.format(n) + '%');
export const time = (unix) => unix ? new Date(unix * 1000).toLocaleString('es-CR', { dateStyle: 'short', timeStyle: 'short' }) : '—';
export const yes = (s) => s === 'running' || s === 'active' || s === 'enforcing';

export function Pill({ positive, children }) {
  return <span className={'pill ' + (positive ? 'positive' : 'negative')}>
    <span className="pill-dot" />{children}
  </span>;
}
export function Title({ title, sub, aside }) {
  return <div className="section-heading"><div><h2>{title}</h2>{sub && <p>{sub}</p>}</div>{aside}</div>;
}
export function Panel({ title, icon: Icon, children, action, className = '' }) {
  return <section className={'panel ' + className}>
    {title && <header className="panel-head"><span className="panel-title">{Icon && <Icon size={17} />} {title}</span>{action}</header>}
    {children}
  </section>;
}
export function Metric({ icon: Icon, label, value, help, percentage }) {
  return <div className="metric-card">
    <div className="metric-top"><Icon size={18}/><span>{label}</span></div>
    <div className="metric-value">{value}</div>
    <div className="metric-bottom">{help}</div>
    {percentage != null && <div className="progress-track"><div className={'progress-fill ' + (percentage >= 90 ? 'danger' : '')} style={{ width: Math.min(100, percentage) + '%' }}/></div>}
  </div>;
}
export function Empty({ icon: Icon = CircleHelp, title, detail }) {
  return <div className="empty"><Icon size={25}/><strong>{title}</strong><p>{detail}</p></div>;
}
export function Trend({ history = [], field = 'cpu', color = 'var(--petal)' }) {
  const values = history.slice(-90);
  const path = values.map((v, i) => {
    const x = values.length === 1 ? 0 : (i / (values.length - 1)) * 640;
    const y = 130 - Math.min(100, Math.max(0, Number(v[field]) || 0)) * 1.2;
    return (i ? 'L' : 'M') + x.toFixed(1) + ',' + y.toFixed(1);
  }).join(' ');
  return <div className="chart-box">
    {values.length < 2 ? <div className="chart-placeholder">El historial aparecerá después de recibir al menos dos muestras (1 minuto entre muestras).</div> :
      <svg viewBox="0 0 640 140" preserveAspectRatio="none" role="img" aria-label={'Evolución de ' + field}>
        {[10, 70, 130].map(y => <line key={y} x1="0" y1={y} x2="640" y2={y} className="chart-grid"/>)}
        <path className="chart-line" d={path} fill="none" style={{ stroke: color }} strokeLinejoin="round" strokeLinecap="round"/>
      </svg>}
  </div>;
}

/* Loads an endpoint, optionally polling. Keeps the last good data on failure. */
export function useLoad(request, path, every = 0) {
  const [state, setState] = useState({ data: null, error: '', loading: !!path });
  const reload = useCallback(async () => {
    if (!path) return;
    setState(s => ({ ...s, loading: true }));
    try {
      const data = await request(path);
      setState({ data, error: '', loading: false });
    } catch (e) { setState(s => ({ data: s.data, error: e.message, loading: false })); }
  }, [request, path]);
  useEffect(() => {
    let alive = true;
    setState({ data: null, error: '', loading: !!path });
    if (!path) return;
    const run = () => request(path)
      .then(data => alive && setState({ data, error: '', loading: false }))
      .catch(e => alive && setState(s => ({ data: s.data, error: e.message, loading: false })));
    run();
    const timer = every ? setInterval(() => { if (!document.hidden) run(); }, every) : 0;
    return () => { alive = false; clearInterval(timer); };
  }, [request, path, every]);
  return { ...state, reload };
}

export function Notice({ kind = 'danger', children, onClose }) {
  return <div className={'notice ' + kind} role={kind === 'danger' ? 'alert' : 'status'}><AlertTriangle size={17}/><span>{children}</span>
    {onClose && <button aria-label="Cerrar aviso" onClick={onClose}><X size={15}/></button>}</div>;
}

export function State({ load, children }) {
  if (load.data) return <>{load.error && <Notice>{load.error}</Notice>}{children(load.data)}</>;
  return <Panel>{load.error ? <Empty icon={AlertTriangle} title="No se pudo cargar" detail={load.error}/>
    : <Empty title="Consultando Fedora…" detail="Puede tardar unos segundos."/>}</Panel>;
}

/* One dialog for every action. `phrase` must be typed; `code` asks for the 2FA code. */
export function Confirm({ title, detail, phrase, code, danger, label, children, onConfirm, onClose }) {
  const [text, setText] = useState('');
  const [digits, setDigits] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const close = e => { if (e.key === 'Escape' && !busy) onClose(); };
    window.addEventListener('keydown', close);
    return () => window.removeEventListener('keydown', close);
  }, [busy, onClose]);
  async function submit(e) {
    e.preventDefault(); setBusy(true); setError('');
    try { await onConfirm({ text, code: digits.trim() }); }
    catch (err) { setError(err.message); setBusy(false); }
  }
  return <div className="modal-overlay" role="presentation" onClick={() => !busy && onClose()}>
    <form className="modal op-confirm" role="dialog" aria-modal="true" aria-label={title} onClick={e => e.stopPropagation()} onSubmit={submit}>
      <h3>{title}</h3>{detail && <p>{detail}</p>}{children}
      {phrase && <label>Escribe <b>{phrase}</b><input autoFocus autoComplete="off" autoCapitalize="characters" value={text} onChange={e => setText(e.target.value)}/></label>}
      {code && <label>Código de verificación<input autoFocus={!phrase} inputMode="numeric" autoComplete="one-time-code" maxLength={20} value={digits} onChange={e => setDigits(e.target.value)}/></label>}
      {error && <div className="form-error" role="alert"><AlertTriangle size={16}/>{error}</div>}
      <div className="modal-buttons"><button type="button" className="btn secondary" disabled={busy} onClick={onClose}>Cancelar</button>
        <button className={'btn ' + (danger ? 'danger' : 'primary')} disabled={busy || (phrase && text !== phrase) || (code && digits.trim().length < 6)}>{busy ? 'Un momento…' : label}</button></div>
    </form></div>;
}

export const post = (request, csrf, path, body = {}) => request(path, { method: 'POST', body: JSON.stringify(body) }, csrf);
