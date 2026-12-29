import React, { useState } from 'react';
import { AlertTriangle, ShieldCheck } from 'lucide-react';
import { Confirm, Panel, Pill, post, useLoad } from './ui.jsx';
import './operations.css';

export default function TwoFactor({ request, csrf }) {
  const load = useLoad(request, '/api/auth/2fa');
  const [password, setPassword] = useState('');
  const [setup, setSetup] = useState(null);
  const [code, setCode] = useState('');
  const [codes, setCodes] = useState(null);
  const [off, setOff] = useState(false);
  const [error, setError] = useState('');
  const step = run => async e => { e.preventDefault(); setError(''); try { await run(); } catch (err) { setError(err.message); } };
  const start = step(async () => { setSetup(await post(request, csrf, '/api/auth/2fa/start', { password })); setPassword(''); });
  const enable = step(async () => { const r = await post(request, csrf, '/api/auth/2fa/enable', { code }); setCodes(r.backup_codes); setSetup(null); setCode(''); load.reload(); });
  const enabled = load.data?.enabled;
  return <Panel title="Verificación en dos pasos" icon={ShieldCheck} action={load.data && <Pill positive={enabled}>{enabled ? 'Activa' : 'Inactiva'}</Pill>}>
    {(error || load.error) && <div className="form-error" role="alert"><AlertTriangle size={16}/>{error || load.error}</div>}
    {codes ? <><p className="hint">Guarda estos códigos fuera del teléfono. Cada uno sirve una vez y no volverán a mostrarse.</p><pre className="op-codes">{codes.join('\n')}</pre><button className="btn primary" onClick={() => setCodes(null)}>Ya los guardé</button></>
      : enabled ? <><p className="hint">Al iniciar sesión y antes de tocar la energía o el firewall se pide un código. Te quedan {load.data.backup_codes} códigos de respaldo.</p><button className="btn secondary" onClick={() => setOff(true)}>Desactivar</button></>
      : setup ? <form className="op-setup" onSubmit={enable}><img src={setup.qr} alt="Código QR para tu app de autenticación" width="190" height="190"/><div><p className="hint">Escanéalo con tu app de autenticación y escribe el código que aparezca. Si no puedes escanear, usa esta clave:</p><code className="op-command">{setup.secret}</code>
        <div className="op-filters"><label className="op-grow">Código<input required inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code} onChange={e => setCode(e.target.value)}/></label><button className="btn primary">Activar</button></div></div></form>
      : load.data && <form onSubmit={start}><p className="hint">Añade un código del teléfono a tu contraseña. Es necesaria para reiniciar Fedora o cambiar el firewall desde aquí.</p><div className="op-filters"><label className="op-grow">Tu contraseña<input type="password" required autoComplete="current-password" value={password} onChange={e => setPassword(e.target.value)}/></label><button className="btn primary">Empezar</button></div></form>}
    {off && <Confirm danger code title="¿Desactivar los dos pasos?" detail="Los controles de energía y firewall dejarán de estar disponibles." label="Desactivar" onClose={() => setOff(false)} onConfirm={async ({ code: c }) => { await post(request, csrf, '/api/auth/2fa/disable', { code: c }); setOff(false); load.reload(); }}/>}
  </Panel>;
}
