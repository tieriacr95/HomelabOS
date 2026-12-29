import React from 'react';
import { ArrowDown, ArrowUp, Clapperboard, Download } from 'lucide-react';
import { Empty, Notice, Panel, State, Title, size, useLoad } from './ui.jsx';
import './operations.css';

const PLAY = { playing: 'Reproduciendo', paused: 'En pausa', buffering: 'Cargando' };
const wait = s => s <= 0 || s >= 8640000 ? '' : s < 3600 ? `${Math.ceil(s / 60)} min` : s < 86400 ? `${Math.round(s / 3600)} h` : `${Math.round(s / 86400)} días`;
const Setup = () => <p className="small-note">Falta conectarlo. En Fedora, ejecuta:<code className="op-command">python3 scripts/media_setup.py</code></p>;

export default function Media({ request }) {
  const load = useLoad(request, '/api/ops/media', 10000);
  return <><Title title="Plex y descargas" sub="Quién está viendo algo y qué se está descargando."/>
    <State load={load}>{({ plex, qbittorrent: qb }) => <div className="split equal op-top">
      <Panel title="Plex" icon={Clapperboard}>{!plex.configured ? <Setup/> : plex.error ? <Notice>{plex.error}</Notice> : !plex.sessions.length ? <Empty icon={Clapperboard} title="Nadie está viendo nada" detail="Las reproducciones aparecerán aquí."/>
        : plex.sessions.map((s, i) => <div className="disk-item" key={i}><div className="disk-line"><strong>{s.title}</strong><span>{PLAY[s.state] || s.state}</span></div>{s.progress != null && <div className="progress-track"><div className="progress-fill" style={{ width: s.progress + '%' }}/></div>}<small>{[s.user, s.device, s.transcoding ? 'Convirtiendo vídeo' : 'Directo'].filter(Boolean).join(' · ')}</small></div>)}</Panel>
      <Panel title="qBittorrent" icon={Download} action={qb.configured && !qb.error && <span className="mono op-speed"><ArrowDown size={14}/>{size(qb.down)}/s <ArrowUp size={14}/>{size(qb.up)}/s</span>}>{!qb.configured ? <Setup/> : qb.error ? <Notice>{qb.error}</Notice> : !qb.torrents.length ? <Empty icon={Download} title="Sin descargas" detail="La lista está vacía."/>
        : <div className="op-scroll">{qb.torrents.map((t, i) => <div className="disk-item" key={i}><div className="disk-line"><strong>{t.name}</strong><span>{t.progress}%</span></div><div className="progress-track"><div className="progress-fill" style={{ width: t.progress + '%' }}/></div>
          <small>{[/error|missing/i.test(t.state) ? 'Con error' : t.progress === 100 ? 'Completo' : t.down ? `${size(t.down)}/s` : 'Sin actividad', t.progress < 100 && wait(t.eta), t.up > 0 && `subiendo a ${size(t.up)}/s`].filter(Boolean).join(' · ')}</small></div>)}</div>}</Panel></div>}</State></>;
}
