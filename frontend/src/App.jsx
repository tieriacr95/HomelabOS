import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity, AlertTriangle, ArrowDownToLine, ArrowUpFromLine, Bell, Box, Check,
  CheckCircle2, ChevronRight, Clock3, Container, Cpu, Package, Archive,
  BellRing, Gauge, TrendingUp, Download, Layers, HardDrive, HeartPulse, LayoutDashboard,
  LogOut, Menu, Monitor, Network, RefreshCw, RotateCw, Server, Settings2, Shield,
  Boxes, Clapperboard, Globe, Power, ScrollText, ShieldCheck, Terminal, Thermometer, Wifi, WifiOff, X, Zap
} from 'lucide-react';
import DockerManager from './DockerManager.jsx';
import PackageManager from './PackageManager.jsx';
import SecurityCenter from './SecurityCenter.jsx';
import OpsExtras from './OpsExtras.jsx';
import BackupCenter from './BackupCenter.jsx';
import AlertsCenter from './AlertsCenter.jsx';
import AdvancedOps from './AdvancedOps.jsx';
import Services from './Services.jsx';
import Storage from './Storage.jsx';
import Journal from './Journal.jsx';
import Control from './Control.jsx';
import Media from './Media.jsx';
import Remote from './Remote.jsx';
import TwoFactor from './TwoFactor.jsx';
import { Empty, Metric, Panel, Pill, Title, Trend, fmt, pct, size, time, yes } from './ui.jsx';
import Scene from './Scene.jsx';
import ThemeSwitch from './ThemeSwitch.jsx';

const tabGroups = [
  { name: 'General', items: [
    { id: 'overview', name: 'Resumen', icon: LayoutDashboard },
    { id: 'services', name: 'Servicios', icon: Boxes },
    { id: 'media', name: 'Plex y descargas', icon: Clapperboard },
    { id: 'health', name: 'Salud global', icon: Layers },
    { id: 'analytics', name: 'Históricos 30 días', icon: TrendingUp }
  ] },
  { name: 'Sistema', items: [
    { id: 'fedora', name: 'Sistema Fedora', icon: Monitor },
    { id: 'storage', name: 'Discos y limpieza', icon: HardDrive },
    { id: 'journal', name: 'Registros y tareas', icon: ScrollText },
    { id: 'control', name: 'Energía y firewall', icon: Power },
    { id: 'packages', name: 'Actualizaciones', icon: Package },
    { id: 'network', name: 'Red y servicios', icon: Network },
    { id: 'remote', name: 'Acceso remoto', icon: Globe },
    { id: 'extras', name: 'Infraestructura', icon: Server }
  ] },
  { name: 'Docker', items: [
    { id: 'docker', name: 'Docker', icon: Container },
    { id: 'images', name: 'Imágenes Docker', icon: Download }
  ] },
  { name: 'Protección', items: [
    { id: 'alerts', name: 'Alertas', icon: BellRing },
    { id: 'backup', name: 'Respaldos', icon: Archive },
    { id: 'security', name: 'Seguridad', icon: ShieldCheck }
  ] },
  { name: 'Panel', items: [
    { id: 'audit', name: 'Actividad', icon: Clock3 },
    { id: 'settings', name: 'Configuración', icon: Settings2 }
  ] }
];
// The phone's bottom bar; every other section stays behind "Más".
const phoneTabs = [
  { id: 'overview', name: 'Resumen', icon: LayoutDashboard },
  { id: 'services', name: 'Servicios', icon: Boxes },
  { id: 'alerts', name: 'Alertas', icon: BellRing },
  { id: 'fedora', name: 'Fedora', icon: Monitor }
];

async function api(path, opts = {}, csrf = null) {
  const headers = { 'Content-Type': 'application/json', ...(opts.headers || {}) };
  if (csrf) headers['X-CSRF-Token'] = csrf;
  const response = await fetch(path, { credentials: 'same-origin', ...opts, headers });
  let json = {};
  try { json = await response.json(); } catch (_) { /* invalid response */ }
  if (!response.ok) {
    const err = new Error(typeof json.detail === 'string' ? json.detail : 'Error de comunicación');
    err.status = response.status;
    throw err;
  }
  return json;
}

// One entry per filesystem: btrfs subvolumes such as / and /home share their space.
function mainDisks(disks = []) {
  const seen = new Set();
  return [...disks].sort((a, b) => a.mount.length - b.mount.length || a.mount.localeCompare(b.mount))
    .filter(d => !d.mount.startsWith('/boot') && !seen.has(d.device) && seen.add(d.device));
}

function RecoveryForm({ onRecovered, onCancel }) {
  const [code, setCode] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function submit(e) {
    e.preventDefault();
    setError('');
    setBusy(true);
    try {
      const result = await api('/api/auth/recover', {
        method: 'POST', body: JSON.stringify({ code: code.trim(), password })
      });
      onRecovered(result.username);
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  }

  return <>
    <h1>Recuperar cuenta</h1>
    <p>Desde la carpeta de HomeLab OS en el servidor, ejecuta este comando para obtener un código válido durante 15 minutos.</p>
    <code className="recovery-command">docker compose exec homelabos python -m app.recovery</code>
    <form onSubmit={submit}>
      <label>Código de recuperación<input type="password" autoComplete="one-time-code" required maxLength={128} value={code} onChange={e => setCode(e.target.value)}/></label>
      <label>Nueva contraseña (mínimo 12 caracteres)<input type="password" autoComplete="new-password" required minLength={12} maxLength={256} value={password} onChange={e => setPassword(e.target.value)}/></label>
      {error && <div role="alert" className="form-error"><AlertTriangle size={16}/>{error}</div>}
      <button className="btn primary full" disabled={busy}>{busy ? 'Restableciendo…' : 'Restablecer contraseña'}</button>
      <button type="button" className="btn secondary full" onClick={onCancel} disabled={busy}>Volver al inicio de sesión</button>
    </form>
  </>;
}

function AuthPage({ configured, onAuth }) {
  const [username, setUsername] = useState('admin');
  const [password, setPassword] = useState('');
  const [token, setToken] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [recovering, setRecovering] = useState(false);
  const [notice, setNotice] = useState('');
  const [code, setCode] = useState(null);
  async function submit(e) {
    e.preventDefault(); setError(''); setBusy(true);
    try {
      const result = await api(configured ? '/api/auth/login' : '/api/auth/setup', {
        method: 'POST',
        body: JSON.stringify(configured ? { username, password, code: code || '' } : { username, password, setup_token: token })
      });
      if (result.code_required) { setCode(''); return; }
      onAuth({ configured: true, authenticated: true, ...result });
    } catch (err) { setError(err.message); } finally { setBusy(false); }
  }
  return <div className="auth-root">
    <Scene/>
    <ThemeSwitch/>
    <div className="auth-card">
      <div className="brand auth-brand"><div className="brand-mark"><Box size={24}/></div><span>HomeLab <b>OS</b></span></div>
      {recovering ? <RecoveryForm onCancel={() => setRecovering(false)} onRecovered={name => {
        setUsername(name);
        setNotice('Contraseña actualizada. Inicia sesión con tu nueva contraseña.');
        setRecovering(false);
      }}/> : <>
        <h1>{configured ? 'Bienvenido de nuevo' : 'Configura tu HomeLab'}</h1>
        <p>{configured ? 'Inicia sesión para administrar tu infraestructura.' : 'Crea la primera cuenta administrativa utilizando el token de instalación.'}</p>
        {notice && <p role="status">{notice}</p>}
        <form onSubmit={submit}>
          <label>Usuario<input autoComplete="username" required minLength={3} value={username} onChange={e => setUsername(e.target.value)} placeholder="admin"/></label>
          <label>Contraseña<input type="password" autoComplete={configured ? 'current-password' : 'new-password'} minLength={configured ? undefined : 12} required value={password} onChange={e => setPassword(e.target.value)} placeholder="Tu contraseña segura"/></label>
          {!configured && <label>Token de instalación<input type="password" required value={token} onChange={e => setToken(e.target.value)} placeholder="HOMELAB_SETUP_TOKEN"/></label>}
          {code !== null && <label>Código de verificación<input autoFocus required inputMode="numeric" autoComplete="one-time-code" maxLength={20} value={code} onChange={e => setCode(e.target.value)}/><small>El de tu app de autenticación o uno de respaldo.</small></label>}
          {error && <div className="form-error"><AlertTriangle size={16}/>{error}</div>}
          <button className="btn primary full" disabled={busy}>{busy ? 'Validando…' : configured ? 'Ingresar al dashboard' : 'Crear administrador'}<ChevronRight size={17}/></button>
          {configured && <button type="button" className="btn secondary full" disabled={busy} onClick={() => {
            setError('');
            setNotice('');
            setPassword('');
            setCode(null);
            setRecovering(true);
          }}>Recuperar cuenta</button>}
        </form>
      </>}
      <div className="auth-foot"><Shield size={15}/> Acceso local con sesiones seguras y controles CSRF</div>
    </div>
  </div>;
}

function ContainerRows({ items, onRestart, compact = false }) {
  return <div className="item-list">{items.map(c => <div className="item-row" key={c.name}>
    <div className={'item-icon ' + (c.state === 'running' ? 'good' : 'muted')}><Container size={18}/></div>
    <div className="item-text"><strong>{c.name}</strong><span>{c.image || 'Imagen desconocida'}{!compact && c.ports ? ' · ' + c.ports : ''}</span></div>
    <span className={'state-text ' + (c.state === 'running' ? 'green' : 'red')}>{c.state === 'running' ? 'Activo' : c.state}</span>
    {!compact && <button className="btn ghost small" title={c.restart_allowed ? 'Reiniciar contenedor' : 'No está en la lista permitida'} disabled={!c.restart_allowed} onClick={() => onRestart(c.name)}><RotateCw size={14}/> Reiniciar</button>}
  </div>)}</div>;
}

function App() {
  const [auth, setAuth] = useState(null);
  const [tab, setTab] = useState('overview');
  const [data, setData] = useState(null);
  const [history, setHistory] = useState([]);
  const [audit, setAudit] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [toast, setToast] = useState('');
  const [restart, setRestart] = useState(null);
  const [mobileMenu, setMobileMenu] = useState(false);
  const [hours, setHours] = useState(24);
  const [installPrompt,setInstallPrompt] = useState(null);

  useEffect(() => { api('/api/auth/status').then(setAuth).catch(() => setAuth({ configured: true, authenticated: false })); }, []);
  useEffect(() => {
    const handler = e => { e.preventDefault();setInstallPrompt(e); };
    window.addEventListener('beforeinstallprompt',handler);
    return ()=>window.removeEventListener('beforeinstallprompt',handler);
  },[]);
  const installApp=async()=> {
    if(!installPrompt)return;
    installPrompt.prompt();
    await installPrompt.userChoice;
    setInstallPrompt(null);
  };
  useEffect(() => {
    if (!mobileMenu) return;
    const close = e => { if (e.key === 'Escape') setMobileMenu(false); };
    window.addEventListener('keydown', close);
    return () => window.removeEventListener('keydown', close);
  }, [mobileMenu]);
  const refresh = useCallback(async (showSpinner = false) => {
    if (showSpinner) setBusy(true);
    try {
      const [d, h] = await Promise.all([api('/api/dashboard'), api('/api/history?hours=' + hours)]);
      setData(d); setHistory(h.items || []); setError('');
    } catch (err) {
      setError(err.message);
      if (err.status === 401) setAuth({ configured: true, authenticated: false });
    } finally { setBusy(false); }
  }, [hours]);
  useEffect(() => {
    if (!auth?.authenticated) return;
    refresh(true);
    const t = setInterval(() => refresh(false), 20000);
    return () => clearInterval(t);
  }, [auth?.authenticated, refresh]);
  useEffect(() => {
    if (tab !== 'audit' || !auth?.authenticated) return;
    api('/api/audit').then(r => setAudit(r.items || [])).catch(e => setError(e.message));
  }, [tab, auth?.authenticated]);
  const host = data?.host;
  const containers = host?.containers || [];
  const running = containers.filter(c => c.state === 'running').length;
  const disks = mainDisks(host?.disks);
  const onlineServices = (data?.services || []).filter(s => s.online).length;
  const agentOnline = !!data?.agent_online;
  const alertCount = data?.alerts?.length || 0;
  const headline = !data ? (error ? 'Sin datos del panel' : 'Consultando tu HomeLab…')
    : !agentOnline ? 'Fedora no responde'
    : alertCount ? (alertCount === 1 ? '1 alerta por revisar' : alertCount + ' alertas por revisar')
    : 'Todo en orden';
  function openTab(id) {
    setTab(id);
    setMobileMenu(false);
    window.scrollTo(0, 0);
  }

  async function doRestart() {
    if (!restart) return;
    setBusy(true);
    try {
      await api('/api/containers/' + encodeURIComponent(restart) + '/restart', {
        method: 'POST', body: JSON.stringify({ confirm: true })
      }, auth.csrf);
      setToast('Se solicitó reiniciar ' + restart);
      setRestart(null);
      await refresh();
    } catch (e) { setToast(e.message); setRestart(null); } finally { setBusy(false); }
  }
  async function logout() {
    try { await api('/api/auth/logout', { method: 'POST' }, auth.csrf); } catch (_) { /* clear local state */ }
    setAuth({ configured: true, authenticated: false });
    setData(null);
  }
  if (!auth) return <div className="app-loading"><Box size={35}/> Cargando HomeLab OS…</div>;
  if (!auth.authenticated) return <AuthPage configured={auth.configured} onAuth={setAuth}/>;

  return <div className="shell">
    <Scene online={data ? agentOnline : null}/>
    <aside id="secciones" className={'sidebar ' + (mobileMenu ? 'sidebar-open' : '')}>
      <div className="brand"><div className="brand-mark"><Box size={21}/></div><span>HomeLab <b>OS</b></span></div>
      <nav className="nav-list" aria-label="Secciones">{tabGroups.map(group => <div className="nav-group" key={group.name}><span>{group.name}</span>
        {group.items.map(t => <button key={t.id} title={t.name} aria-current={tab === t.id ? 'page' : undefined} className={'nav-item ' + (tab === t.id ? 'selected' : '')} onClick={() => openTab(t.id)}><t.icon size={19}/><span>{t.name}</span></button>)}
      </div>)}</nav>
      <div className="sidebar-bottom">
        <button className="user-item" title="Cerrar sesión" onClick={logout}><div className="avatar">{auth.username?.slice(0,1).toUpperCase()}</div><span><strong>{auth.username}</strong><small>Cerrar sesión</small></span><LogOut size={17}/></button>
      </div>
    </aside>
    {mobileMenu && <div className="mobile-overlay" onClick={() => setMobileMenu(false)}/>}
    <main className="main">
      <div className="topbar">
        <div className="live-tag"><span className={agentOnline ? 'live-dot' : 'live-dot off'}/>{agentOnline ? 'Monitor activo' : 'Agente desconectado'}</div>
        <ThemeSwitch/>
        <button className="icon-button" title="Actualizar ahora" aria-label="Actualizar ahora" onClick={() => refresh(true)} disabled={busy}><RefreshCw size={17} className={busy ? 'spin' : ''}/></button>
      </div>
      <div className="content">
        {error && <div className="notice danger"><AlertTriangle size={17}/>{error}<button onClick={() => setError('')}><X size={15}/></button></div>}
        {toast && <div className="notice info"><Check size={17}/>{toast}<button onClick={() => setToast('')}><X size={15}/></button></div>}
        <div className="view" key={tab}>
        {tab === 'overview' && <>
          <div className="section-heading"><div><h1>{headline}</h1>
            <div className="overview-status"><Pill positive={agentOnline}>{agentOnline ? host?.hostname || 'Host disponible' : 'Host sin conexión'}</Pill><span>Última lectura: {time(data?.timestamp)}</span></div></div></div>
          <div className="metrics three">
            <Metric icon={Cpu} label="Procesador" value={pct(host?.cpu?.percent)} help={host ? host.cpu.cores + ' hilos lógicos' : 'Agente no conectado'} percentage={host?.cpu?.percent}/>
            <Metric icon={Gauge} label="Memoria RAM" value={pct(host?.memory?.percent)} help={host ? size(host.memory.used) + ' utilizados' : 'Sin datos'} percentage={host?.memory?.percent}/>
            <Metric icon={Container} label="Contenedores" value={agentOnline ? String(running) : '—'} help={host?.docker_error ? 'Docker no disponible' : containers.length + ' en total'}/>
            {disks.map(d => <Metric key={d.device} icon={HardDrive} label={d.mount === '/' ? 'Disco principal' : d.mount.split('/').pop()} value={pct(d.percent)} help={size(d.free) + ' disponibles de ' + size(d.total)} percentage={d.percent}/>)}
          </div>
          <div className="split two-thirds"><Panel title="Rendimiento del sistema" icon={Activity} action={<select value={hours} onChange={e => setHours(Number(e.target.value))} aria-label="Rango de historial"><option value="1">1 hora</option><option value="6">6 horas</option><option value="24">24 horas</option><option value="168">7 días</option></select>}>
            <div className="chart-label"><span className="color-dot"/><strong>CPU</strong><span className="chart-current">{pct(host?.cpu?.percent)}</span></div><Trend history={history} field="cpu"/>
            <div className="chart-label"><span className="color-dot gold"/><strong>RAM</strong><span className="chart-current">{pct(host?.memory?.percent)}</span></div><Trend history={history} field="memory" color="var(--gold)"/>
          </Panel><Panel title="Estado y alertas" icon={Bell} action={<span className={'count-tag' + (alertCount ? ' some' : '')}>{alertCount}</span>}>
            {(data?.alerts || []).length === 0 ? <Empty icon={CheckCircle2} title="Sin alertas" detail="No se detectan umbrales excedidos ni servicios caídos."/> : <div className="alerts">{data.alerts.map((a,i) => <div className="alert-row" key={i}><AlertTriangle size={16}/><span>{a.message}</span></div>)}</div>}
          </Panel></div>
          <div className="split equal"><Panel title="Contenedores Docker" icon={Container} action={<button className="text-button" onClick={() => openTab('docker')}>Ver todos <ChevronRight size={15}/></button>}>
            {containers.length ? <ContainerRows compact items={containers.slice(0,5)}/> : <Empty icon={Container} title="No hay contenedores visibles" detail={host?.docker_error || 'Conecta el agente para descubrir Docker.'}/>}
          </Panel><Panel title="Servicios monitoreados" icon={HeartPulse} action={<button className="text-button" onClick={() => openTab('network')}>Explorar <ChevronRight size={15}/></button>}>
            {(data?.services || []).length ? <div className="item-list">{data.services.map(s => <div className="item-row" key={s.name}><div className={'item-icon ' + (s.online ? 'good' : 'muted')}><Server size={18}/></div><div className="item-text"><strong>{s.name}</strong><span>{s.latency_ms != null ? s.latency_ms + ' ms' : s.error || s.url}</span></div><Pill positive={s.online}>{s.online ? 'Online' : 'Offline'}</Pill></div>)}</div> : <Empty icon={HeartPulse} title="Sin monitores configurados" detail="Actívalos desde la sección Servicios."/>}
          </Panel></div>
        </>}
        {tab === 'fedora' && <>
          <Title title="Sistema Fedora" sub="Recursos y procesos reales, consultados desde el agente nativo." aside={<Pill positive={agentOnline}>{agentOnline ? host.hostname : 'Sin conexión'}</Pill>}/>
          <div className="metrics three"><Metric icon={Cpu} label="CPU" value={pct(host?.cpu?.percent)} help={host ? host.cpu.cores + ' hilos' : 'No disponible'} percentage={host?.cpu?.percent}/><Metric icon={Gauge} label="RAM" value={pct(host?.memory?.percent)} help={size(host?.memory?.used) + ' / ' + size(host?.memory?.total)} percentage={host?.memory?.percent}/><Metric icon={Clock3} label="Tiempo encendido" value={host ? Math.floor(host.uptime_seconds/86400) + ' días' : '—'} help={host ? Math.floor((host.uptime_seconds%86400)/3600) + ' horas adicionales' : 'Sin conexión'}/></div>
          <div className="split equal"><Panel title="Particiones y almacenamiento" icon={HardDrive}>{host?.disks?.length ? host.disks.map(d => <div className="disk-item" key={d.mount}><div className="disk-line"><strong>{d.mount}</strong><span>{size(d.used)} / {size(d.total)}</span></div><div className="progress-track"><div className={'progress-fill ' + (d.percent >= 85 ? 'danger' : '')} style={{width: d.percent + '%'}}/></div><small>{d.device} · {d.fstype} · {pct(d.percent)}</small></div>) : <Empty title="Sin datos de disco" detail="Inicia el agente Fedora."/>}</Panel>
          <Panel title="Servicios systemd" icon={Settings2}>{host?.services ? Object.entries(host.services).map(([name,state]) => <div className="service-row" key={name}><div className="service-name"><Server size={16}/>{name}</div><Pill positive={yes(state)}>{state}</Pill></div>) : <Empty title="Sin datos de servicios" detail="Inicia el agente Fedora."/>}</Panel></div>
          <div className="split equal"><Panel title="Procesos por consumo de RAM" icon={Activity}>{host?.processes?.length ? <div className="item-list">{host.processes.map(p => <div className="item-row" key={p.pid}><div className="item-icon muted"><Terminal size={17}/></div><div className="item-text"><strong>{p.name || 'Proceso'}</strong><span>PID {p.pid} · {p.user}</span></div><span className="mono">{size(p.rss)}</span></div>)}</div> : <Empty title="Sin datos de procesos" detail="El agente recopila los principales procesos."/>}</Panel>
          <Panel title="Detalles del equipo" icon={Thermometer}><div className="kv"><span>Hostname</span><strong>{host?.hostname || '—'}</strong></div><div className="kv"><span>Carga (1, 5, 15 min)</span><strong>{host?.cpu?.load?.map(n => fmt.format(n)).join(' · ') || '—'}</strong></div><div className="kv"><span>SELinux</span><strong>{host?.selinux || '—'}</strong></div><div className="kv"><span>Tráfico recibido</span><strong>{size(host?.network?.bytes_recv)}</strong></div>{host?.temperatures?.length ? host.temperatures.map((t,i) => <div className="kv" key={i}><span>{t.label}</span><strong>{t.celsius}°C</strong></div>) : <div className="small-note">Sensores de temperatura no disponibles en este equipo.</div>}</Panel></div>
        </>}
        {tab === 'services' && <Services request={api} csrf={auth.csrf}/>}
        {tab === 'media' && <Media request={api}/>}
        {tab === 'storage' && <Storage request={api} csrf={auth.csrf} disks={host?.disks}/>}
        {tab === 'journal' && <Journal request={api} csrf={auth.csrf}/>}
        {tab === 'control' && <Control request={api} csrf={auth.csrf} onSettings={() => openTab('settings')}/>}
        {tab === 'remote' && <Remote request={api}/>}
        {tab === 'docker' && <DockerManager request={api} csrf={auth.csrf}/>}
        {tab === 'health' && <AdvancedOps request={api} csrf={auth.csrf} mode="health"/>}
        {tab === 'analytics' && <AdvancedOps request={api} csrf={auth.csrf} mode="analytics"/>}
        {tab === 'images' && <AdvancedOps request={api} csrf={auth.csrf} mode="images"/>}
        {tab === 'extras' && <OpsExtras request={api} csrf={auth.csrf}/>}
        {tab === 'backup' && <BackupCenter request={api} csrf={auth.csrf}/>}
        {tab === 'alerts' && <AlertsCenter request={api} csrf={auth.csrf}/>}
        {tab === 'packages' && <PackageManager request={api} csrf={auth.csrf}/>}
        {tab === 'network' && <>
          <Title title="Red y servicios" sub="Comprobaciones HTTP y estado de la conectividad del host."/>
          <div className="metrics three"><Metric icon={ArrowDownToLine} label="Datos recibidos" value={size(host?.network?.bytes_recv)} help="Acumulado desde arranque"/><Metric icon={ArrowUpFromLine} label="Datos enviados" value={size(host?.network?.bytes_sent)} help="Acumulado desde arranque"/><Metric icon={Wifi} label="Servicios online" value={(data?.services || []).length ? onlineServices + '/' + data.services.length : '0'} help="Monitores habilitados"/></div>
          <Panel title="Endpoints monitoreados" icon={HeartPulse}>{(data?.services || []).length ? data.services.map(s => <div className="service-row" key={s.name}><div className="service-detail"><strong>{s.name}</strong><small>{s.url}</small></div><div className="service-actions"><span>{s.latency_ms == null ? '—' : s.latency_ms + ' ms'}</span><Pill positive={s.online}>{s.online ? 'Disponible' : 'Sin respuesta'}</Pill></div></div>) : <Empty icon={WifiOff} title="Todavía no hay verificaciones activas" detail="Actívalos desde la sección Servicios."/>}</Panel>
          <div className="hint"><Network size={17}/> Las verificaciones se ejecutan localmente. Activa únicamente URLs que tú controles.</div>
        </>}
        {tab === 'security' && <SecurityCenter request={api}/>}
        {tab === 'audit' && <>
          <Title title="Registro de actividad" sub="Acciones de acceso y administración realizadas desde HomeLab OS." aside={<button className="btn secondary" onClick={() => api('/api/audit').then(r=>setAudit(r.items||[]))}><RefreshCw size={16}/> Actualizar</button>}/>
          <Panel title="Eventos recientes" icon={Clock3}>{audit.length ? <div className="item-list">{audit.map(a => <div className="item-row" key={a.id}><div className="item-icon good"><Activity size={17}/></div><div className="item-text"><strong>{a.action} · {a.target}</strong><span>{a.actor} · {time(a.timestamp)}</span></div><Pill positive={a.result === 'ok'}>{a.result}</Pill></div>)}</div> : <Empty icon={Clock3} title="Sin eventos" detail="Los inicios de sesión y reinicios de contenedores se registran aquí."/>}</Panel>
        </>}
        {tab === 'settings' && <>
          <Title title="Configuración" sub="Información del despliegue y conexiones del HomeLab."/>
          <TwoFactor request={api} csrf={auth.csrf}/>
          <Panel title="Instalar en móvil" icon={Monitor}>
            <p className="hint">En iPhone abre HomeLab OS mediante HTTPS en Safari, pulsa Compartir y elige «Añadir a pantalla de inicio». Se requiere acceso seguro (por ejemplo Cloudflare Access). No se guardan datos de la sesión sin conexión.</p>
            {installPrompt&&<button className="btn primary" onClick={installApp}>Instalar aplicación</button>}
          </Panel>
          <Panel title="Conexiones" icon={Settings2}><div className="kv"><span>Interfaz web</span><strong>127.0.0.1:8091</strong></div><div className="kv"><span>Agente host</span><Pill positive={agentOnline}>{agentOnline ? 'Conectado' : 'Desconectado'}</Pill></div><div className="kv"><span>Monitores activos</span><strong>{data?.services?.length || 0}</strong></div><div className="kv"><span>Cuenta</span><strong>{auth.username}</strong></div></Panel>
          <Panel title="Próximos pasos" icon={Zap}><div className="settings-steps"><div><span>01</span><p><strong>Conecta el agente:</strong> ejecuta bash scripts/install.sh desde Fedora.</p></div><div><span>02</span><p><strong>Servicios:</strong> abre Servicios y pulsa «Vigilar» en los que quieras comprobar.</p></div><div><span>03</span><p><strong>Permisos:</strong> ejecuta python3 scripts/authorize.py para elegir qué contenedores y servicios se pueden controlar.</p></div><div><span>04</span><p><strong>Acceso externo:</strong> configura Cloudflare Tunnel + Access antes de habilitar acceso desde Internet.</p></div></div></Panel>
        </>}
        </div>
        <footer className="footer"><span>HomeLab OS v0.7.0</span><span>Diseñado para Fedora Linux · Actualización automática cada 20 s</span></footer>
      </div>
    </main>
    <nav className="tabbar" aria-label="Secciones principales">
      {phoneTabs.map(t => <button key={t.id} aria-current={tab === t.id ? 'page' : undefined} className={tab === t.id ? 'selected' : ''} onClick={() => openTab(t.id)}><t.icon size={22}/>{t.name}</button>)}
      <button className={phoneTabs.some(t => t.id === tab) ? '' : 'selected'} aria-expanded={mobileMenu} aria-controls="secciones" onClick={() => setMobileMenu(true)}><Menu size={22}/>Más</button>
    </nav>
    {restart && <div className="modal-overlay" role="presentation" onClick={() => setRestart(null)}><div className="modal" role="dialog" aria-modal="true" aria-label="Confirmar reinicio" onClick={e => e.stopPropagation()}><div className="modal-icon"><RotateCw size={24}/></div><h3>¿Reiniciar contenedor?</h3><p>Se reiniciará <strong>{restart}</strong>. Esto puede interrumpir temporalmente el servicio.</p><div className="modal-buttons"><button className="btn secondary" onClick={() => setRestart(null)}>Cancelar</button><button className="btn primary" disabled={busy} onClick={doRestart}>Sí, reiniciar</button></div></div></div>}
  </div>;
}
export default App;
