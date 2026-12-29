import React, { useState } from 'react';
import { Play, Search } from 'lucide-react';
import { Confirm, Empty, Notice, Panel, Pill, State, Title, post, time, useLoad } from './ui.jsx';
import './operations.css';

const LEVELS = ['Emergencia', 'Alerta', 'Crítico', 'Error', 'Aviso', 'Nota', 'Info', 'Detalle'];
const TIMER = { ok: 'Bien', failed: 'Falló', running: 'En marcha', never: 'Sin ejecutar' };

function Logs({ request }) {
  const [form, setForm] = useState({ unit: '', scope: 'system', since: '24h', priority: 'warning', text: '' });
  const [query, setQuery] = useState(form);
  const load = useLoad(request, '/api/ops/journal?' + new URLSearchParams(query));
  const units = useLoad(request, '/api/extras/systemd');
  const names = units.data?.groups.find(g => g.scope === form.scope)?.items || [];
  const set = key => e => setForm({ ...form, [key]: e.target.value, ...(key === 'scope' ? { unit: '' } : {}) });
  const same = JSON.stringify(form) === JSON.stringify(query);
  return <><Panel><form className="op-filters" onSubmit={e => { e.preventDefault(); same ? load.reload() : setQuery(form); }}>
    <label>Origen<select value={form.scope} onChange={set('scope')}><option value="system">Fedora</option><option value="user">Mi usuario</option></select></label>
    <label>Servicio<select value={form.unit} onChange={set('unit')}><option value="">Todos</option>{names.map(u => <option key={u.name}>{u.name}</option>)}</select></label>
    <label>Gravedad<select value={form.priority} onChange={set('priority')}><option value="all">Todo</option><option value="warning">Avisos y errores</option><option value="err">Errores</option><option value="crit">Críticos</option></select></label>
    <label>Periodo<select value={form.since} onChange={set('since')}><option value="1h">1 hora</option><option value="6h">6 horas</option><option value="24h">24 horas</option><option value="7d">7 días</option><option value="30d">30 días</option></select></label>
    <label className="op-grow">Contiene<input value={form.text} maxLength={100} onChange={set('text')} placeholder="Texto del mensaje"/></label>
    <button className="btn primary" disabled={load.loading}><Search size={15}/> Buscar</button></form></Panel>
    <State load={load}>{d => <Panel title={d.items.length === 200 ? 'Los 200 más recientes' : `${d.items.length} mensajes`}>{d.error && <Notice>{d.error}</Notice>}
      {d.items.map((i, n) => <div className={'op-entry' + (i.priority <= 3 ? ' bad' : i.priority === 4 ? ' warn' : '')} key={n}><span className="mono">{time(i.at)}</span><span className="op-level">{LEVELS[i.priority]}</span><div><strong>{i.unit}</strong><p>{i.message}</p></div></div>)}
      {!d.items.length && !d.error && <Empty title="Sin resultados" detail="Prueba con otro periodo o menos filtros."/>}</Panel>}</State></>;
}

function Timers({ request, csrf }) {
  const load = useLoad(request, '/api/ops/timers', 15000);
  const [ask, setAsk] = useState(null);
  const [note, setNote] = useState('');
  return <State load={load}>{d => <>{note && <Notice kind="info" onClose={() => setNote('')}>{note}</Notice>}
    {['user', 'system'].map(scope => <Panel key={scope} title={scope === 'user' ? 'Tus tareas' : 'Tareas de Fedora'}>
      {d.errors.includes(scope) && <Notice>No se pudieron leer estas tareas.</Notice>}
      <div className="item-list">{d.items.filter(t => t.scope === scope).map(t => <div className="item-row op-wrap" key={t.name}><div className="item-text"><strong>{t.name.replace(/\.timer$/, '')}</strong><span>Última: {time(t.last)} · Próxima: {time(t.next)}</span></div>
        <Pill positive={t.state !== 'failed'}>{TIMER[t.state]}{t.state === 'failed' && t.exit_code !== '0' ? ` (${t.exit_code})` : ''}</Pill>
        {t.runnable && <button className="btn small" disabled={t.state === 'running'} onClick={() => setAsk(t)}><Play size={14}/> Ejecutar</button>}</div>)}</div></Panel>)}
    {ask && <Confirm title="¿Ejecutar ahora?" detail={`Se inicia ${ask.service} sin esperar a su hora.`} phrase={'EJECUTAR ' + ask.name} label="Ejecutar" onClose={() => setAsk(null)}
      onConfirm={async ({ text }) => { await post(request, csrf, '/api/ops/timers/run', { name: ask.name, confirmation_text: text }); setNote('Tarea iniciada: ' + ask.name); setAsk(null); load.reload(); }}/>}</>}</State>;
}

export default function Journal({ request, csrf }) {
  const [tab, setTab] = useState('logs');
  return <><Title title="Registros y tareas" sub="Lo que ha ido anotando Fedora y lo que hace por su cuenta."/>
    <div className="op-tabs">{[['logs', 'Registros'], ['timers', 'Tareas programadas']].map(([id, name]) => <button key={id} aria-pressed={tab === id} className={tab === id ? 'active' : ''} onClick={() => setTab(id)}>{name}</button>)}</div>
    {tab === 'logs' ? <Logs request={request}/> : <Timers request={request} csrf={csrf}/>}</>;
}
