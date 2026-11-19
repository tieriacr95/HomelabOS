# Instalación de HomeLab OS en Fedora

HomeLab OS corre en **http://localhost:8091**. Tiene dos componentes:

- **Web + API**: Docker Compose, red del host, FastAPI + React. Solo escucha 127.0.0.1:8091.
- **Agente nativo**: servicio systemd de usuario, escucha 127.0.0.1:18765. No requiere root.

El agente consulta datos reales de Fedora con psutil, systemctl y la CLI de Docker. La API no monta el socket de Docker ni ejecuta comandos arbitrarios.

## Requisitos

Fedora Workstation, Python 3 con venv, Docker Engine accesible a tu usuario, Docker Compose v2 y systemd --user. El Dockerfile requiere Internet para descargar dependencias durante la compilación.

### Primer despliegue

~~~bash
git clone https://github.com/tieriacr95/HomelabOS.git
cd HomelabOS
bash scripts/install.sh
~~~

Si el repositorio es privado, autentícate con GitHub antes de clonar. No ejecutes el script con sudo.

El instalador:
1. Crea .env con tokens aleatorios (permisos 600) si no existe.
2. Prepara data/ (permisos 700).
3. Instala psutil en un entorno virtual local.
4. Registra y arranca homelabos-agent como servicio de usuario.
5. Construye y arranca la aplicación mediante Docker Compose.

Abre **http://localhost:8091**. Para crear la primera cuenta introduce usuario, contraseña de 12 caracteres como mínimo y el token:

~~~bash
grep '^HOMELAB_SETUP_TOKEN=' .env
~~~

Para comprobar el servicio:

~~~bash
docker compose ps
docker compose logs -f homelabos
systemctl --user status homelabos-agent
journalctl --user -u homelabos-agent -n 80 --no-pager
curl -fsS http://127.0.0.1:8091/api/health
~~~

Si quieres que el agente se ejecute cuando cierres sesión de Fedora, activa el lingering de systemd para tu usuario mediante loginctl con privilegios administrativos; hazlo solo si lo necesitas.

## Recuperar la cuenta administrativa

1. En el servidor, abre una terminal en la carpeta de HomeLab OS y ejecuta `docker compose exec homelabos python -m app.recovery`.
2. En la pantalla de inicio de sesión, pulsa **Recuperar cuenta**. Introduce el código de la terminal y una nueva contraseña de entre 12 y 256 caracteres.
3. Pulsa **Restablecer contraseña**. El formulario de inicio de sesión mostrará tu nombre de usuario. Ingresa con la nueva contraseña.

El código caduca a los 15 minutos. Generar otro invalida el anterior. Al restablecer la contraseña, el código se consume y se cierran todas las sesiones de esa cuenta.

## Habilitar monitores

Edita config/services.json:

~~~json
[
  {"name": "Plex", "url": "http://127.0.0.1:32400/identity", "enabled": true},
  {"name": "Mi servicio", "url": "http://127.0.0.1:3000/health", "enabled": true}
]
~~~

No des por supuesto que los puertos del ejemplo coinciden con los de tus aplicaciones. Los cambios en config/services.json se cargan en cada lectura del dashboard y no requieren reconstruir contenedores.

## Docker Manager 2.0 — Fase A

El panel Docker incluye inventario, proyectos Compose, imágenes, redes y volúmenes, estadísticas por contenedor y logs actualizados cada 5 segundos. También permite iniciar, detener y reiniciar contenedores autorizados. Consulta [Docker Manager 2.0](DOCKER_MANAGER.md) para detalles y controles de seguridad.

## Reinicios, inicio y detención de contenedores

Predeterminado: **ningún contenedor puede iniciarse, detenerse ni reiniciarse desde el panel**. Para habilitar algunos, edita .env:

~~~dotenv
HOMELAB_ALLOWED_CONTAINERS=plex,homepage
~~~

Y sincroniza el agente con esta configuración:

~~~bash
python3 scripts/install_agent.py
systemctl --user daemon-reload
systemctl --user restart homelabos-agent
~~~

El usuario Fedora que ejecuta el agente debe tener acceso normal a la CLI de Docker. No uses chmod 666 sobre /var/run/docker.sock; pertenecer al grupo docker implica permisos muy amplios sobre el host, por lo que debes proteger la sesión y las credenciales.

## Actualizar

~~~bash
git pull --ff-only
bash scripts/install.sh
~~~

El instalador no sustituye .env ni borra la base de datos.

## Actualizaciones Fedora (Fase B)

La pestaña **Actualizaciones** permite consultar DNF5 y Flatpak en modo lectura. Para activar actualizaciones DNF y Flatpak del sistema debes instalar de manera explícita un helper root revisable:

~~~bash
bash scripts/install_package_helper.sh
~~~

Esto configura dos comandos exactos en sudoers y vuelve a registrar el servicio del agente con un aislamiento de systemd menos restrictivo; consulta [documentación y riesgos](PACKAGE_MANAGER.md).

## Security Center v0.4

Abre la sección **Seguridad** para inspeccionar SELinux, firewalld, SSH, puertos abiertos, eventos de autenticación y hardening del kernel. El agente no necesita permisos root; cualquier fuente inaccesible se señala como no disponible. Consulta [Security Center](SECURITY_CENTER.md) para el alcance y los límites.

## Acceso remoto

El despliegue está diseñado para **localhost** por defecto. No publiques directamente el puerto sin autenticación adicional. Si usas Cloudflare Tunnel, protege la ruta con Cloudflare Access y HTTPS.

**Importante:** como la web escucha 127.0.0.1, un contenedor cloudflared en modo bridge no puede alcanzar esa dirección del host. Para el túnel usa un cloudflared nativo en el host o una configuración segura equivalente (p. ej. host networking). No conviertas el enlace web en 0.0.0.0 solo para facilitar el túnel.

Con acceso por HTTPS establece HOMELAB_COOKIE_SECURE=true en .env y reinicia la web. Las sesiones creadas previamente desde HTTP ya no servirán desde localhost mientras Secure esté habilitado; úsalo para el hostname HTTPS.

## Backups cifrados

HomeLab OS proporciona scripts/backup.sh basado en restic. Requiere instalar restic y establecer HOMELAB_RESTIC_REPOSITORY y HOMELAB_RESTIC_PASSWORD_FILE (la contraseña se almacena fuera del repositorio).

~~~bash
restic -r /ruta/a/backup-repo --password-file /ruta/segura/restic-password init
export HOMELAB_RESTIC_REPOSITORY=/ruta/a/backup-repo
export HOMELAB_RESTIC_PASSWORD_FILE=/ruta/segura/restic-password
bash scripts/backup.sh
~~~

El script realiza una copia coherente de SQLite antes de enviarla cifrada a restic. Prueba una restauración sobre un entorno aislado antes de confiar en los respaldos.

## Resolución de problemas

- **Agente desconectado**: comprueba systemctl --user y que HOMELAB_AGENT_TOKEN coincida entre .env y ~/.config/homelabos/agent.env.
- **Docker no disponible**: prueba docker ps con el mismo usuario que ejecuta el agente.
- **Puerto ocupado**: revisa ss -ltnp | grep :8091; detén el proceso que ocupa ese puerto antes de iniciar HomeLab OS.
- **Problemas con SELinux**: conserva las opciones :Z en compose.yaml, comprueba permisos del directorio data y revisa audit.log antes de cambiar políticas. No desactives SELinux para solucionar problemas de montaje.
- **La interfaz muestra datos vacíos**: no se simulan métricas; el agente debe estar activo y correctamente autenticado.

## Alcance de esta versión

Implementado: autenticación inicial y login, panel responsive, métricas Fedora, temperaturas disponibles, disco, procesos, servicios systemd, Docker Manager 2.0 (contenedores, imágenes, redes, volúmenes, proyectos Compose, métricas, logs y acciones opt-in), comprobaciones HTTP, alertas por umbral, historial SQLite y auditoría básica, backup cifrado manual y pruebas CI.

Pendiente para futuras versiones: tareas automáticas, análisis avanzado de seguridad, restauración asistida, asistente IA y administración multi-host.

## Backup & Recovery v0.5

El panel Respaldos permite crear y verificar snapshots cifrados con restic, consultar el inventario de recursos y preparar recuperaciones aisladas. No se habilitan trabajos automáticos durante la instalación. Sigue [Backup & Recovery](BACKUP_RECOVERY.md) para crear un repositorio privado con contraseña local y elegir recursos. [Recovery](RECOVERY.md) explica cómo probar y realizar una recuperación controlada.

## Alertas y automatizaciones v0.6

La sección **Alertas** implementa incidentes persistentes, reglas de monitoreo, avisos por Telegram y evaluaciones programadas. La funcionalidad está desactivada hasta que el propietario configure el bot, active el timer y habilite las reglas. Consulta [Alertas y automatizaciones](ALERTS_AUTOMATIONS.md).
