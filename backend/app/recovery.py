"""Issue a short-lived account recovery code from the server console."""
import secrets

from . import store


def main():
    code = secrets.token_urlsafe(32)
    if not store.issue_recovery_code(code):
        raise SystemExit("Primero configura la cuenta administrativa en HomeLab OS.")
    print("Código de recuperación válido durante 15 minutos")
    print(code)


if __name__ == "__main__":
    main()
