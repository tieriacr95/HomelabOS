import React, { useEffect, useState } from 'react';
import { Power, RotateCw, Shield } from 'lucide-react';
import { Confirm, Notice, Panel, Pill, State, Title, post, time, useLoad } from './ui.jsx';
import './operations.css';

function Energy({ request, csrf, ready }) {
  const load = useLoad(request, '/api/ops/power', 15000);
  const [ask, setAsk] = useState(null);
  const [error, setError] = useState('');
  const cancel = async () => { try { await post(request, csrf, '/api/ops/power/cancel'); load.reload(); } catch (e) { setError(e.message); } };
  const texts = { reboot: ['¿Reiniciar Fedora?', 'Reiniciar'], poweroff: ['¿Apagar Fedora?', 'Apagar'] };
  return <State load={load}>{d => <Panel title="Energía" icon={Power} action={<Pill positive={!d.reboot_needed}>{!d.checked ? 'Sin comprobar' : d.reboot_needed ? 'Conviene reiniciar' : 'No hace falta reiniciar'}</Pill>}>
    {error && <Notice onClose={() => setError('')}>{error}</Notice>}
    {d.scheduled && <Notice kind="info">{d.scheduled.mode === 'poweroff' ? 'Se apagará' : 'Se reiniciará'} a las {time(d.scheduled.at)}.</Notice>}
    {d.reboot_needed && <p className="hint">Se actualizó después de arrancar: {d.reasons.join(', ')}.</p>}
    <div className="kv"><span>Kernel en uso</span><strong>{d.kernel}</strong></div>
    {!d.available && <p className="small-note">Falta autorizarlo en Fedora:<code className="op-command">bash scripts/install_system_helper.sh</code></p>}
    <div className="op-actions op-main">{d.scheduled ? <button className="btn primary" onClick={cancel}>Cancelar</button>
      : <><button className="btn secondary" disabled={!ready || !d.available} onClick={() => setAsk('reboot')}><RotateCw size={15}/> Reiniciar</button>
        <button className="btn secondary" disabled={!ready || !d.available} onClick={() => setAsk('poweroff')}><Power size={15}/> Apagar</button></>}</div>
    {ask && <Confirm danger code title={texts[ask][0]} phrase={d.phrases[ask]} label={texts[ask][1]} onClose={() => setAsk(null)}
      detail={'Ocurrirá dentro de un minuto y podrás cancelarlo. ' + (ask === 'poweroff' ? 'Para volver a encenderlo tendrás que estar delante del equipo.' : 'Todos los servicios se interrumpirán.')}
      onConfirm={async ({ text, code }) => { await post(request, csrf, '/api/ops/power', { action: ask, confirmation_text: text, code }); setAsk(null); load.reload(); }}/>}
  </Panel>}</State>;
}

function Firewall({ request, csrf, ready }) {
  const load = useLoad(request, '/api/ops/firewall', 5000);
  const [ask, setAsk] = useState(null);
  const [value, setValue] = useState('');
  const [zone, setZone] = useState('');
  const [until, setUntil] = useState(0);
  const [now, setNow] = useState(Date.now());
  const [note, setNote] = useState(null);
  useEffect(() => { if (!until) return; const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, [until]);
  const decide = async keep => { try { await post(request, csrf, '/api/ops/firewall/' + (keep ? 'confirm' : 'undo')); setNote({ kind: 'info', text: keep ? 'Cambio guardado' : 'Cambio deshecho' }); } catch (e) { setNote({ kind: 'danger', text: e.message }); } setUntil(0); load.reload(); };
  return <State load={load}>{d => { const first = zone || d.zones[0]?.name || ''; const blocked = !ready || !d.available || !!d.pending;
    const request_ = (verb, z, kind, v) => setAsk({ verb, zone: z, kind, value: v });
    const left = Math.max(0, Math.ceil((until - now) / 1000));
    return <Panel title="Firewall" icon={Shield} action={<Pill positive={d.running}>{d.running ? 'Activo' : 'Apagado'}</Pill>}>
      {note && <Notice kind={note.kind} onClose={() => setNote(null)}>{note.text}</Notice>}
      {d.pending && <div className="notice info op-pending" role="status"><span><strong>{d.pending.verb === 'add' ? 'Abierto' : 'Cerrado'}: {d.pending.value}.</strong> Comprueba que todo sigue funcionando. {left ? `Se deshará en ${left} s` : 'Se deshará enseguida'} si no lo guardas.</span>
        <div className="op-actions"><button className="btn secondary" onClick={() => decide(false)}>Deshacer</button><button className="btn primary" onClick={() => decide(true)}>Guardar cambio</button></div></div>}
      {!d.available && <p className="small-note">Para hacer cambios falta autorizarlo en Fedora:<code className="op-command">bash scripts/install_system_helper.sh</code></p>}
      {d.zones.map(z => <div className="op-zone" key={z.name}><h4>{z.name}</h4>{[...z.ports.map(p => ['port', p]), ...z.services.map(s => ['service', s])].map(([kind, v]) => <div className="kv" key={kind + v}><span className="op-name">{kind === 'port' ? 'Puerto ' : 'Servicio '}{v}</span><button className="text-button" disabled={blocked} onClick={() => request_('remove', z.name, kind, v)}>Cerrar</button></div>)}
        {z.ports.some(p => { const [a, b] = p.split('/')[0].split('-').map(Number); return b - a > 1000; }) && <p className="small-note">Esta zona ya permite un rango enorme de puertos: cualquier programa que escuche ahí es accesible desde tu red.</p>}</div>)}
      <form className="op-filters" onSubmit={e => { e.preventDefault(); const v = value.trim().toLowerCase(); request_('add', first, /^\d/.test(v) ? 'port' : 'service', /^\d+(-\d+)?$/.test(v) ? v + '/tcp' : v); }}>
        {d.zones.length > 1 && <label>Zona<select value={first} onChange={e => setZone(e.target.value)}>{d.zones.map(z => <option key={z.name}>{z.name}</option>)}</select></label>}
        <label className="op-grow">Abrir puerto o servicio<input required value={value} maxLength={41} onChange={e => setValue(e.target.value)} placeholder="8443/tcp o https"/></label><button className="btn secondary" disabled={blocked || !first}>Abrir</button></form>
      <p className="small-note">Los puertos que publica Docker no pasan por estas reglas: aparecen en Seguridad.</p>
      {ask && <Confirm code danger={ask.verb === 'remove'} title={`¿${ask.verb === 'add' ? 'Abrir' : 'Cerrar'} ${ask.value}?`} detail="El cambio se deshace solo a los 90 segundos si no lo guardas, por si pierdes el acceso." phrase={(ask.verb === 'add' ? 'ABRIR ' : 'CERRAR ') + ask.value} label={ask.verb === 'add' ? 'Abrir' : 'Cerrar'} onClose={() => setAsk(null)}
        onConfirm={async ({ text, code }) => { const r = await post(request, csrf, '/api/ops/firewall/try', { ...ask, confirmation_text: text, code }); setNow(Date.now()); setUntil(Date.now() + r.seconds * 1000); setAsk(null); setValue(''); load.reload(); }}/>}
    </Panel>; }}</State>;
}

export default function Control({ request, csrf, onSettings }) {
  const factor = useLoad(request, '/api/auth/2fa');
  const ready = !!factor.data?.enabled;
  return <><Title title="Energía y firewall" sub="Cada cambio pide un código nuevo de tu app de autenticación."/>
    {factor.data && !ready && <div className="notice info op-pending"><span>Activa la verificación en dos pasos para usar estos controles.</span><button className="btn primary op-inline" onClick={onSettings}>Activar</button></div>}
    <div className="split equal op-top"><div><Energy request={request} csrf={csrf} ready={ready}/></div><div><Firewall request={request} csrf={csrf} ready={ready}/></div></div></>;
}
