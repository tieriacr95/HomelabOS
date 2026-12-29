"""Routes for host administration, kept apart from the original dispatcher."""
import re
from urllib.parse import parse_qs, unquote

try:
    from . import (catalog, cleanup, container_update, disks, firewall, journal, media, power,
                   remote, timers)
except ImportError:
    import catalog
    import cleanup
    import container_update
    import disks
    import firewall
    import journal
    import media
    import power
    import remote
    import timers

UPDATE = re.compile(r"/v1/updates/([^/]+)/(preview|apply)")
# Codes the panel knows how to explain. Anything else is reported as "failed".
PUBLIC = {
    "system_helper_missing", "helper_failed", "change_pending", "no_change", "revert_timer_failed",
    "firewall_rejected", "nothing_pending", "already_reverted", "power_failed", "confirmation_required",
    "selection_changed", "docker_unavailable", "scan_running", "update_running", "not_http",
    "defined_in_file", "service_not_found", "port_not_published", "container_not_running",
    "unsupported_container", "backup_not_configured", "image_ref_unsupported", "timer_start_failed",
    "timer_not_found", "container_not_allowlisted", "zone_not_active", "invalid_rule",
}


def _guard(action):
    try:
        return 200, action()
    except PermissionError as exc:
        status, code = 403, str(exc)
    except KeyError:  # A field is missing from the request.
        status, code = 422, ""
    except LookupError as exc:
        status, code = 404, exc.args[0] if exc.args else ""
    except RuntimeError as exc:
        status, code = 409, str(exc)
    except (ValueError, TypeError, AttributeError) as exc:
        status, code = 422, str(exc)
    except Exception as exc:  # A collector bug must not drop the connection.
        print("operations: " + type(exc).__name__, flush=True)
        status, code = 500, ""
    return status, {"error": code if code in PUBLIC else "failed"}


def get(path, query, containers, units):
    args = {k: v[0] for k, v in parse_qs(query, keep_blank_values=True).items()}
    routes = {
        "/v1/services": lambda: catalog.catalog(containers, units),
        "/v1/services/monitored": lambda: {"items": catalog.monitored()},
        "/v1/disks": disks.status,
        "/v1/cleanup": cleanup.inventory,
        "/v1/cleanup/scans": cleanup.scans,
        "/v1/timers": timers.inventory,
        "/v1/power": power.status,
        "/v1/firewall": firewall.status,
        "/v1/remote": lambda: remote.status(args.get("refresh") == "true"),
        "/v1/media": media.status,
        "/v1/updates/jobs": container_update.jobs,
        "/v1/journal": lambda: journal.search(
            args.get("unit", ""), args.get("scope", "system"), args.get("since", "24h"),
            args.get("priority", "all"), args.get("text", ""), int(args.get("limit", "200"))),
    }
    if path in routes:
        return _guard(routes[path])
    match = UPDATE.fullmatch(path)
    if match and match[2] == "preview":
        return _guard(lambda: container_update.preview(unquote(match[1]), containers))
    return None


def post(path, body, containers):
    text = body.get("confirmation_text", "")
    routes = {
        "/v1/services/watch": lambda: catalog.watch(body["id"], body["port"]),
        "/v1/services/unwatch": lambda: catalog.unwatch(body["url"]),
        "/v1/cleanup/remove": lambda: cleanup.remove(body["containers"], body["images"], body["cache"], text),
        "/v1/cleanup/scan": lambda: cleanup.scan(body["mount"]),
        "/v1/timers/run": lambda: timers.run_now(body["name"], text),
        "/v1/power": lambda: power.execute(body["action"], text),
        "/v1/firewall/try": lambda: firewall.change(body["verb"], body["zone"], body["kind"], body["value"], text),
        "/v1/firewall/confirm": lambda: firewall.resolve(True),
        "/v1/firewall/undo": lambda: firewall.resolve(False),
    }
    if path in routes:
        return _guard(routes[path])
    match = UPDATE.fullmatch(path)
    if match and match[2] == "apply":
        return _guard(lambda: container_update.submit(
            unquote(match[1]), text, body["running_image_id"], body["backup"], containers))
    return None


def handles_post(path):
    return path.startswith(("/v1/services/", "/v1/cleanup/", "/v1/timers/", "/v1/firewall/", "/v1/updates/")) \
        or path == "/v1/power"
