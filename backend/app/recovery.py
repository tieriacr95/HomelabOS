"""Issue a short-lived account recovery code from the server console."""
import secrets
import sys

from . import store


def main():
    if sys.argv[1:] == ["--disable-2fa"]:
        if not store.remove_factor():
            raise SystemExit("La verificación en dos pasos no estaba activa.")
        print("Verificación en dos pasos desactivada. Inicia sesión solo con tu contraseña.")
        return
    code = secrets.token_urlsafe(32)
    if not store.issue_recovery_code(code):
        raise SystemExit("Primero configura la cuenta administrativa en HomeLab OS.")
    print("Código de recuperación válido durante 15 minutos")
    print(code)


if __name__ == "__main__":
    main()
