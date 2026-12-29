import React, { useEffect, useMemo, useState } from 'react';
import { ArrowLeft, ArrowUpCircle, ChevronRight, Container, ExternalLink, Eye, EyeOff, Play, RefreshCw, RotateCw, Server, Square } from 'lucide-react';
import { Confirm, Empty, Notice, Panel, Pill, State, Title, Trend, post, time, useLoad } from './ui.jsx';
import './operations.css';

const STATES = { active: 'Activo', partial: 'Incompleto', stopped: 'Detenido', inactive: 'Detenido', failed: 'Falló' };
const VERBS = { start: 'Iniciar', stop: 'Detener', restart: 'Reiniciar' };
const UPDATE_ERRORS = {
  pull_failed: 'No se pudo descargar la imagen.', backup_failed: 'Falló el respaldo previo, así que no se actualizó.',
  image_changed_since_preview: 'El contenedor cambió mientras confirmabas.', create_failed: 'La versión nueva no arrancó.',
  unhealthy: 'La versión nueva no llegó a funcionar.'
};
const local = ['localhost', '127.0.0.1'].includes(location.hostname);
const address = (service, port) => local || !service.public_url ? `http://${local ? location.hostname : '127.0.0.1'}:${port}/` : service.public_url;

function Logs({ request, service }) {
  const [name, setName] = useState(service.containers[0]?.name || '');
  const [since, setSince] = useState('1h');
  const path = service.kind === 'docker'
    ? `/api/docker/containers/${encodeURIComponent(name)}/logs?tail=200&since=${since}`
    : `/api/ops/journal?scope=user&unit=${encodeURIComponent(service.unit)}&since=${since}`;
  const load = useLoad(request, path);
  const text = service.kind === 'docker' ? load.data?.logs
    : load.data?.items.slice().reverse().map(i => time(i.at) + '  ' + i.message).join('\n');
  return <Panel title="Registros" action={<div className="op-actions">
    {service.containers.length > 1 && <select aria-label="Contenedor" value={name} onChange={e => setName(e.target.value)}>{service.containers.map(c => <option key={c.name}>{c.name}</option>)}</select>}
    <select aria-label="Periodo" value={since} onChange={e => setSince(e.target.value)}><option value="1h">1 hora</option><option value="24h">24 horas</option></select>
    <button className="icon-button" aria-label="Actualizar registros" onClick={load.reload}><RefreshCw size={16}/></button></div>}>
    {load.error && <Notice>{load.error}</Notice>}
    <pre className="op-log" tabIndex={0} aria-label="Registros del servicio">{text || (load.loading ? 'Cargando…' : 'Sin mensajes en este periodo.')}</pre>
  </Panel>;
}

function Usage({ request, service }) {
  const stats = useLoad(request, '/api/docker/stats', 15000);
  const running = service.containers.filter(c => c.state === 'running');
  const [name, setName] = useState(running[0]?.name || '');
  const history = useLoad(request, name ? `/api/extras/containers/${encodeURIComponent(name)}/history?hours=24` : null);
  const rows = (stats.data?.items || []).filter(i => running.some(c => c.name === i.name));
  if (!running.length) return <Panel title="Consumo"><Empty title="Está detenido" detail="Inícialo para ver cuánto consume."/></Panel>;
  return <Panel title="Consumo" action={running.length > 1 && <select aria-label="Contenedor del gráfico" value={name} onChange={e => setName(e.target.value)}>{running.map(c => <option key={c.name}>{c.name}</option>)}</select>}>
    {rows.map(r => <div className="kv" key={r.name}><span>{r.name}</span><strong>{r.cpu} CPU · {r.memory.split(' / ')[0]}</strong></div>)}
    <div className="chart-label"><span className="color-dot"/><strong>CPU, últimas 24 horas</strong></div>
    <Trend history={history.data?.items || []} field="cpu_percent"/>
  </Panel>;
}

function Detail({ request, csrf, service, backupAt, onBack, onChanged }) {
  const [ask, setAsk] = useState(null);
  const [note, setNote] = useState(null);
  const jobs = useLoad(request, service.kind === 'docker' ? '/api/ops/updates/jobs' : null, 4000);
  const job = jobs.data?.items.find(j => service.containers.some(c => c.name === j.container));
  const finished = job?.finished;
  useEffect(() => { if (finished) onChanged(); }, [finished]);
  const done = text => { setAsk(null); setNote({ kind: 'info', text }); onChanged(); };
  const fail = e => setNote({ kind: 'danger', text: e.message });

  async function act(verb, container) {
    try {
      if (service.kind === 'systemd') {
        const phrase = verb.toUpperCase() + ' ' + service.unit;
        setAsk({ title: `¿${VERBS[verb]} ${service.name}?`, phrase, danger: verb === 'stop', label: VERBS[verb],
          run: async ({ text }) => { await post(request, csrf, `/api/extras/systemd/user/${encodeURIComponent(service.unit)}/${verb}`, { confirm: true, confirmation_text: text }); done(`${VERBS[verb]}: ${service.name}`); } });
        return;
      }
      const project = !container && service.id.startsWith('project:');
      const target = `${project ? 'project' : 'container'}/${encodeURIComponent(container || service.name)}/${verb}`;
      const plan = await request('/api/docker/plan/' + target);
      setAsk({ title: `¿${VERBS[verb]} ${plan.name}?`, detail: (project ? `Afecta a ${plan.containers.length} contenedores. ` : '') + (plan.critical.length ? 'Otros servicios pueden depender de este.' : ''),
        phrase: plan.confirmation_phrase, danger: verb === 'stop', label: VERBS[verb],
        run: async ({ text }) => {
          const r = await post(request, csrf, '/api/docker/execute/' + target, { confirm: true, confirmation_text: text });
          if (!r.ok) throw new Error(`Falló en ${r.failed}: ${r.error}`);
          done(`${VERBS[verb]}: ${plan.name}`);
        } });
    } catch (e) { fail(e); }
  }
  async function update(container) {
    try {
      const plan = await request(`/api/ops/updates/${encodeURIComponent(container)}/preview`);
      let backup = plan.backup_available;
      setAsk({ title: `¿Actualizar ${container}?`, phrase: plan.confirmation_phrase, label: 'Actualizar',
        detail: 'Se descarga la versión nueva y se reemplaza el contenedor con la misma configuración. Si no funciona, vuelve la anterior.',
        extra: <>{!plan.has_healthcheck && <p>Este contenedor no informa de su salud: solo se comprobará que siga encendido.</p>}
          {plan.backup_available ? <label className="op-check"><input type="checkbox" defaultChecked onChange={e => { backup = e.target.checked; }}/> Hacer antes un respaldo de lo configurado en Respaldos</label>
            : <p>No hay respaldos configurados. Volver atrás recupera el programa, no los datos que la versión nueva haya modificado.</p>}</>,
        run: async ({ text }) => { await post(request, csrf, `/api/ops/updates/${encodeURIComponent(container)}/apply`, { running_image_id: plan.running_image_id, backup, confirmation_text: text }); done('Actualización en marcha'); jobs.reload(); } });
    } catch (e) { fail(e); }
  }
  async function toggle(port, monitor) {
    try {
      if (monitor) await post(request, csrf, '/api/ops/services/unwatch', { url: monitor.url });
      else await post(request, csrf, '/api/ops/services/watch', { id: service.id, port });
      done(monitor ? 'Ya no se vigila' : 'Ahora se vigila');
    } catch (e) { fail(e); }
  }
  const on = service.state === 'active' || service.state === 'partial';
  return <>
    <Title title={service.name} sub={service.kind === 'docker' ? `${service.containers.length} ${service.containers.length === 1 ? 'contenedor' : 'contenedores'}` : 'Servicio de usuario en Fedora'}
      aside={<button className="btn secondary" onClick={onBack}><ArrowLeft size={16}/> Servicios</button>}/>
    {note && <Notice kind={note.kind} onClose={() => setNote(null)}>{note.text}</Notice>}
    {job && (!job.finished || Date.now() / 1000 - job.finished < 3600) && <Notice kind={job.state === 'failed' ? 'danger' : 'info'}>
      {job.container}: {job.state === 'failed' ? (UPDATE_ERRORS[job.error] || 'No se pudo actualizar.') + (job.still_running ? ' La versión anterior sigue funcionando.' : ' El contenedor está detenido: revísalo.') : job.step}</Notice>}
    <div className="split equal op-top">
      <Panel title="Estado" action={<Pill positive={service.state === 'active'}>{STATES[service.state] || service.state}</Pill>}>
        <div className="op-actions op-main">
          {!on && <button className="btn primary" disabled={!service.allowed} onClick={() => act('start')}><Play size={15}/> Iniciar</button>}
          {on && <button className="btn secondary" disabled={!service.allowed} onClick={() => act('restart')}><RotateCw size={15}/> Reiniciar</button>}
          {on && <button className="btn secondary" disabled={!service.allowed} onClick={() => act('stop')}><Square size={15}/> Detener</button>}
          {service.public_url && <a className="btn secondary" href={service.public_url} target="_blank" rel="noreferrer"><ExternalLink size={15}/> Abrir en Internet</a>}
        </div>
        {!service.allowed && <p className="small-note">Para controlarlo desde aquí, autorízalo en Fedora:<code className="op-command">python3 scripts/authorize.py {service.kind === 'docker' ? service.containers.map(c => c.name).join(' ') : service.unit}</code></p>}
        <div className="kv"><span>Último respaldo</span><strong>{service.backup.length ? (backupAt ? time(backupAt) : 'Configurado, sin hacer') : 'No incluido'}</strong></div>
        {service.ports.length === 0 && <div className="kv"><span>Puertos</span><strong>Ninguno en este equipo</strong></div>}
        {service.ports.map(port => { const m = service.monitors.find(x => new URL(x.url).port === String(port));
          return <div className="kv" key={port}><a className="op-link" href={address(service, port)} target="_blank" rel="noreferrer">Puerto {port} <ExternalLink size={13}/></a>
            {m?.source === 'file' ? <span className="mono">Vigilado (services.json)</span>
              : <button className="text-button" onClick={() => toggle(port, m)}>{m ? <><EyeOff size={15}/> Dejar de vigilar</> : <><Eye size={15}/> Vigilar</>}</button>}</div>; })}
      </Panel>
      {service.kind === 'docker' ? <Usage request={request} service={service}/> : <Logs request={request} service={service}/>}
    </div>
    {service.kind === 'docker' && <><Panel title="Contenedores"><div className="item-list">{service.containers.map(c => <div className="item-row op-wrap" key={c.name}>
      <div className={'item-icon ' + (c.state === 'running' ? 'good' : 'muted')}><Container size={18}/></div>
      <div className="item-text"><strong>{c.name}</strong><span>{c.image} · {c.status}</span></div>
      <div className="op-actions">{service.containers.length > 1 && <button className="btn small" disabled={!c.allowed} onClick={() => act(c.state === 'running' ? 'restart' : 'start', c.name)}>{c.state === 'running' ? 'Reiniciar' : 'Iniciar'}</button>}
        <button className="btn small" disabled={!c.allowed || c.state !== 'running' || (job && !job.finished)} onClick={() => update(c.name)}><ArrowUpCircle size={15}/> Actualizar</button></div></div>)}</div></Panel>
      <Logs request={request} service={service}/></>}
    {ask && <Confirm title={ask.title} detail={ask.detail} phrase={ask.phrase} danger={ask.danger} label={ask.label} onConfirm={ask.run} onClose={() => setAsk(null)}>{ask.extra}</Confirm>}
  </>;
}

export default function Services({ request, csrf }) {
  const load = useLoad(request, '/api/ops/services', 30000);
  const [open, setOpen] = useState(null);
  const [note, setNote] = useState(null);
  const service = useMemo(() => load.data?.items.find(s => s.id === open), [load.data, open]);
  const show = id => { setOpen(id); window.scrollTo(0, 0); };
  async function watch(s) {
    try { await post(request, csrf, '/api/ops/services/watch', { id: s.id, port: s.ports[0] }); setNote({ kind: 'info', text: `Ahora se vigila ${s.name}` }); load.reload(); }
    catch (e) { setNote({ kind: 'danger', text: `${s.name}: ${e.message}` }); }
  }
  if (service) return <Detail key={service.id} request={request} csrf={csrf} service={service} backupAt={load.data.backup_at} onBack={() => show(null)} onChanged={load.reload}/>;
  return <><Title title="Servicios" sub="Todo lo que ofrece este Fedora. Abre uno para ver sus registros, su consumo y sus controles." aside={<button className="btn secondary" disabled={load.loading} onClick={load.reload}><RefreshCw size={16}/> Actualizar</button>}/>
    {note && <Notice kind={note.kind} onClose={() => setNote(null)}>{note.text}</Notice>}
    <State load={load}>{data => { const fresh = data.items.filter(s => s.state === 'active' && s.ports.length && !s.monitors.length);
      const row = s => <div className="item-row" key={s.id}><button className="op-row" onClick={() => show(s.id)}>
        <span className={'item-icon ' + (s.state === 'active' ? 'good' : 'muted')}>{s.kind === 'docker' ? <Container size={18}/> : <Server size={18}/>}</span>
        <span className="item-text"><strong>{s.name}</strong><span>{[s.ports.length && 'Puerto ' + s.ports.slice(0, 3).join(', '), s.monitors.length && 'Vigilado', s.backup.length && 'Con respaldo', s.public_url && 'En Internet'].filter(Boolean).join(' · ') || 'Sin puertos'}</span></span>
        <Pill positive={s.state === 'active'}>{STATES[s.state] || s.state}</Pill><ChevronRight size={17}/></button></div>;
      return <>{!data.docker && <Notice>Docker no responde: solo se muestran los servicios de Fedora.</Notice>}
        {fresh.length > 0 && <Panel title="Sin vigilar todavía"><p className="hint">Estos servicios están encendidos, pero el panel no comprueba si responden.</p>
          {fresh.map(s => <div className="kv" key={s.id}><span className="op-name">{s.name} · puerto {s.ports[0]}</span><button className="btn small" onClick={() => watch(s)}><Eye size={15}/> Vigilar</button></div>)}</Panel>}
        <Panel title="Todos los servicios"><div className="item-list">{data.items.map(row)}</div></Panel>
        {data.unmatched.length > 0 && <Panel title="Monitores sin servicio local">{data.unmatched.map(m => <div className="kv" key={m.url}><span>{m.name}</span><strong>{m.url}</strong></div>)}</Panel>}</>; }}</State></>;
}
