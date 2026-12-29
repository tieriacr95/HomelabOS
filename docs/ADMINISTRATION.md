# Administrar Fedora y sus servicios (v0.7.0)

## Actualizar

~~~bash
bash scripts/install.sh
~~~

Hay que actualizar el agente y el contenedor a la vez; ese script hace las dos cosas.

## Permisos opcionales

| Para | Ejecuta en Fedora |
| --- | --- |
| Controlar y actualizar contenedores o servicios de usuario | `python3 scripts/authorize.py NOMBRE...` |
| Ver Plex y qBittorrent | `python3 scripts/media_setup.py` |
| Reiniciar, apagar y cambiar el firewall | `bash scripts/install_system_helper.sh` y dos pasos en Configuración |

`authorize.py` sin argumentos muestra lo autorizado; con `--remove` lo retira.

## Cómo funciona

- **Servicios**: agrupa proyectos Compose, contenedores sueltos en marcha y unidades de `~/.config/systemd/user`. «Vigilar» guarda el monitor en `~/.config/homelabos/services.json`; `config/services.json` sigue siendo tuyo y tiene prioridad.
- **Actualizar un contenedor**: descarga la imagen, hace el respaldo si lo eliges, detiene y renombra el contenedor, crea otro con la misma configuración y espera a que esté sano (hasta 2 minutos). Si falla, vuelve el anterior. Volver atrás **no** deshace cambios que la versión nueva haya hecho en los datos. Si el agente se corta a mitad, el anterior queda como `NOMBRE-homelabos-previo`.
- **Limpieza**: solo contenedores detenidos, imágenes sin usar y caché. Nunca usa `--force` ni borra volúmenes.
- **Previsión de llenado**: tendencia de los últimos 30 días; necesita 3 días de datos.
- **Firewall**: el cambio se aplica temporalmente y un temporizador de root lo deshace a los 90 segundos. Solo «Guardar cambio» lo hace permanente. Docker publica puertos sin pasar por estas reglas.
- **Energía**: un minuto de margen para cancelar.
- **Túneles**: se leen de los registros de cloudflared. El panel no sabe si Cloudflare Access protege cada dirección.

## Verificación en dos pasos

Se activa en Configuración. Si pierdes el teléfono y los códigos de respaldo:

~~~bash
docker compose exec homelabos python -m app.recovery --disable-2fa
~~~

## Seguridad

El agente conserva su aislamiento. `system-helper` pertenece a root, valida cada argumento y no acepta comandos libres. Se ejecuta en una unidad temporal, porque sudo no funciona dentro del aislamiento; esto también corrige las actualizaciones de DNF desde el panel.

La exigencia del código está en el servidor web. Quien ya controle tu usuario de Fedora puede llamar al helper sin él.
