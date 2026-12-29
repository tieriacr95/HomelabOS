import React, { useState } from 'react';
import { HardDrive, Search, Trash2 } from 'lucide-react';
import { Confirm, Empty, Notice, Panel, Pill, State, Title, pct, post, size, time, useLoad } from './ui.jsx';
import './operations.css';

const count = (n, one, many) => `${n} ${n === 1 ? one : many}`;

function fill(forecast) {
  if (!forecast?.ready) return 'Previsión de llenado disponible tras 3 días de datos';
  if (!forecast.days_left) return 'No está creciendo';
  return `Se llenaría en unos ${forecast.days_left} días, a ${size(forecast.per_day)} al día`;
}

function Health({ request, disks = [] }) {
  const load = useLoad(request, '/api/ops/disks');
  return <State load={load}>{data => <><div className="split equal">{data.items.map(d => <Panel key={d.id} title={d.model} icon={HardDrive}
    action={<Pill positive={d.known && !d.problems.length}>{!d.known ? 'Sin datos' : d.problems.length ? 'Revisar' : 'Sano'}</Pill>}>
    {d.problems.map(p => <Notice key={p}>{p}</Notice>)}
    <div className="kv"><span>Tipo</span><strong>{d.kind}</strong></div>
    <div className="kv"><span>Temperatura</span><strong>{d.celsius == null ? '—' : d.celsius + ' °C'}</strong></div>
    <div className="kv"><span>Tiempo encendido</span><strong>{d.hours == null ? '—' : d.hours.toLocaleString('es-CR') + ' h'}</strong></div>
    <div className="kv"><span>Última lectura SMART</span><strong>{time(d.updated)}</strong></div>
    {disks.filter(x => d.mounts.includes(x.mount) && !x.mount.startsWith('/boot')).map(x => <div className="disk-item" key={x.mount}><div className="disk-line"><strong>{x.mount}</strong><span>{size(x.free)} libres</span></div>
      <div className="progress-track"><div className={'progress-fill ' + (x.percent >= 85 ? 'danger' : '')} style={{ width: x.percent + '%' }}/></div><small>{pct(x.percent)} · {fill(data.forecast[x.mount])}</small></div>)}
  </Panel>)}</div>{!data.items.length && <Panel><Empty title="Sin discos con SMART" detail={data.error || 'Fedora no informa de la salud de ningún disco.'}/></Panel>}</>}</State>;
}

function Choice({ title, note, items, chosen, onChange }) {
  const all = items.length > 0 && items.every(i => chosen.has(i.id));
  const set = (ids, on) => { const next = new Set(chosen); ids.forEach(i => on ? next.add(i) : next.delete(i)); onChange(next); };
  return <Panel title={`${title} (${items.length})`} action={items.length > 0 && <button className="text-button" onClick={() => set(items.map(i => i.id), !all)}>{all ? 'Quitar todos' : 'Elegir todos'}</button>}>
    <p className="hint">{note}</p>
    <div className="op-scroll">{items.map(i => <label className="item-row op-pick" key={i.id}><input type="checkbox" checked={chosen.has(i.id)} onChange={e => set([i.id], e.target.checked)}/>
      <span className="item-text"><strong>{i.name}</strong><span>{i.detail}</span></span><span className="mono">{i.size}</span></label>)}</div>
    {!items.length && <Empty title="Nada que limpiar" detail="Todo está en uso."/>}</Panel>;
}

function Cleanup({ request, csrf }) {
  const load = useLoad(request, '/api/ops/cleanup');
  const [containers, setContainers] = useState(new Set());
  const [images, setImages] = useState(new Set());
  const [cache, setCache] = useState(false);
  const [ask, setAsk] = useState(false);
  const [note, setNote] = useState(null);
  const total = containers.size + images.size + (cache ? 1 : 0);
  async function remove({ text }) {
    const r = await post(request, csrf, '/api/ops/cleanup/remove', { containers: [...containers], images: [...images], cache, confirmation_text: text });
    setAsk(false); setContainers(new Set()); setImages(new Set()); setCache(false);
    setNote(r.ok ? { kind: 'info', text: 'Limpieza terminada' } : { kind: 'danger', text: `Se borraron ${r.removed}. No se pudo con el resto: ${r.failed[0]}` });
    load.reload();
  }
  return <State load={load}>{d => !d.connected ? <Notice>{d.error}</Notice> : <>
    {note && <Notice kind={note.kind} onClose={() => setNote(null)}>{note.text}</Notice>}
    <div className="split equal">
      <Choice title="Contenedores detenidos" chosen={containers} onChange={setContainers} note="Se borra el contenedor y lo que guardara dentro. Sus volúmenes se conservan."
        items={d.containers.map(c => ({ id: c.id, name: c.name, size: c.size.split(' ')[0], detail: [c.project && 'Parte de ' + c.project, c.image, c.status].filter(Boolean).join(' · ') }))}/>
      <Choice title="Imágenes sin usar" chosen={images} onChange={setImages} note="Ningún contenedor las usa. Las que creaste en este equipo habría que volver a construirlas."
        items={d.images.map(i => ({ id: i.id, name: i.tags.join(', ') || 'Sin nombre', size: i.size, detail: 'Creada ' + i.created }))}/></div>
    <div className="split equal"><Panel title="Caché de construcción">{d.cache ? <label className="item-row op-pick"><input type="checkbox" checked={cache} onChange={e => setCache(e.target.checked)}/><span className="item-text"><strong>Borrar la caché sin usar</strong><span>La próxima construcción será más lenta</span></span><span className="mono">{d.cache.reclaimable}</span></label> : <Empty title="Sin caché" detail="No hay nada que borrar."/>}</Panel>
      <Panel title={`Volúmenes sin usar (${d.volumes.length})`}><p className="hint">Solo informativo. Pueden contener datos, así que el panel nunca los borra.</p>{d.volumes.map(v => <div className="kv" key={v}><strong className="op-left">{v}</strong></div>)}</Panel></div>
    <div className="op-bar"><span>{total ? `${count(containers.size, 'contenedor', 'contenedores')}, ${count(images.size, 'imagen', 'imágenes')}${cache ? ' y la caché' : ''}` : 'Elige qué borrar'}</span><button className="btn danger" disabled={!total} onClick={() => setAsk(true)}><Trash2 size={15}/> Borrar</button></div>
    {ask && <Confirm danger title="¿Borrar la selección?" detail={`${count(containers.size, 'contenedor', 'contenedores')}, ${count(images.size, 'imagen', 'imágenes')}${cache ? ' y la caché de construcción' : ''}. No se puede deshacer.`} phrase={d.phrase} label="Borrar" onConfirm={remove} onClose={() => setAsk(false)}/>}
  </>}</State>;
}

function Folders({ request, csrf, disks = [] }) {
  const load = useLoad(request, '/api/ops/cleanup/scans', 5000);
  const [error, setError] = useState('');
  const start = async mount => { setError(''); try { await post(request, csrf, '/api/ops/cleanup/scan', { mount }); load.reload(); } catch (e) { setError(e.message); } };
  return <>{error && <Notice>{error}</Notice>}<div className="split equal">{disks.filter(d => !d.mount.startsWith('/boot')).map(d => { const s = load.data?.items.find(x => x.mount === d.mount); const max = s?.items[0]?.bytes || 1;
    return <Panel key={d.mount} title={d.mount} icon={HardDrive} action={<button className="btn small" disabled={s?.state === 'running'} onClick={() => start(d.mount)}><Search size={15}/> {s?.state === 'running' ? 'Analizando…' : 'Analizar'}</button>}>
      {s?.error && <Notice>{s.error}</Notice>}
      {!s && <p className="hint">Mide las carpetas más grandes. En discos con muchos archivos puede tardar varios minutos.</p>}
      {s?.state === 'done' && <p className="hint">Medido el {time(s.finished)}. Las carpetas sin permiso de lectura no se cuentan.</p>}
      <div className="op-scroll">{s?.items.map(i => <div className="disk-item" key={i.path}><div className="disk-line"><strong>{i.path}</strong><span>{size(i.bytes)}</span></div><div className="progress-track"><div className="progress-fill" style={{ width: 100 * i.bytes / max + '%' }}/></div></div>)}</div></Panel>; })}</div></>;
}

export default function Storage({ request, csrf, disks }) {
  const [tab, setTab] = useState('health');
  return <><Title title="Discos y limpieza" sub="Salud de tus discos, qué ocupa el espacio y qué se puede borrar."/>
    <div className="op-tabs">{[['health', 'Salud'], ['cleanup', 'Limpiar Docker'], ['folders', 'Carpetas grandes']].map(([id, name]) => <button key={id} aria-pressed={tab === id} className={tab === id ? 'active' : ''} onClick={() => setTab(id)}>{name}</button>)}</div>
    {tab === 'health' && <Health request={request} disks={disks}/>}{tab === 'cleanup' && <Cleanup request={request} csrf={csrf}/>}{tab === 'folders' && <Folders request={request} csrf={csrf} disks={disks}/>}</>;
}
