import React from 'react';
import { ExternalLink, Globe, Network, RefreshCw } from 'lucide-react';
import { Empty, Panel, Pill, State, Title, useLoad } from './ui.jsx';
import './operations.css';

export default function Remote({ request }) {
  const load = useLoad(request, '/api/ops/remote');
  return <><Title title="Acceso remoto" sub="Qué se puede abrir desde fuera de tu casa y qué dispositivos están conectados." aside={<button className="btn secondary" disabled={load.loading} onClick={load.reload}><RefreshCw size={16}/> Actualizar</button>}/>
    <State load={load}>{({ tunnels, tailscale }) => <div className="split equal op-top"><div>
      {tunnels.map(t => <Panel key={t.name} title="Túnel de Cloudflare" icon={Globe} action={<Pill positive={t.running}>{t.running ? 'Conectado' : 'Detenido'}</Pill>}>
        <p className="hint">Contenedor {t.name}. El panel no puede ver si estas direcciones piden iniciar sesión en Cloudflare Access.</p>
        {t.routes.map(r => <div className="kv" key={r.hostname + r.path}><a className="op-link" href={'https://' + r.hostname} target="_blank" rel="noreferrer">{r.hostname}{r.path && ' ' + r.path} <ExternalLink size={13}/></a><strong>{r.service.replace(/^https?:\/\//, '')}</strong></div>)}
        {t.running && !t.routes.length && <Empty title="Sin direcciones visibles" detail="El túnel no ha anotado su configuración en los registros."/>}</Panel>)}
      {!tunnels.length && <Panel title="Túnel de Cloudflare" icon={Globe}><Empty title="Ninguno" detail="No hay contenedores de cloudflared."/></Panel>}</div>
      <Panel title="Tailscale" icon={Network} action={<Pill positive={tailscale.running}>{!tailscale.installed ? 'No disponible' : tailscale.running ? 'Conectado' : 'Desconectado'}</Pill>}>
        {tailscale.installed && !tailscale.running && <p className="small-note">Para conectarlo, en Fedora:<code className="op-command">sudo tailscale up</code></p>}
        {tailscale.running && tailscale.devices.map(d => <div className="service-row" key={d.name + d.address}><div className="service-detail"><strong>{d.name}{d.self ? ' (este equipo)' : ''}</strong><small>{[d.os, d.address].filter(Boolean).join(' · ')}</small></div><Pill positive={d.online}>{d.online ? 'En línea' : 'Desconectado'}</Pill></div>)}</Panel></div>}</State></>;
}
