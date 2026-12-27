"""Password hashing with scrypt.

Stored as scrypt:<salt hex>:<hash hex>, with no "$" in it, so it's safe in an env file.
"""
import hashlib
import hmac
import os
import sys

N, R, P = 2 ** 15, 8, 1
MAXMEM = 64 * 1024 * 1024


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=N, r=R, p=P, maxmem=MAXMEM, dklen=32)
    return f"scrypt:{salt.hex()}:{digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        kind, salt, digest = stored.split(":")
        if kind != "scrypt":
            return False
        attempt = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=N, r=R, p=P,
                                 maxmem=MAXMEM, dklen=32)
    except ValueError:
        return False
    return hmac.compare_digest(attempt.hex(), digest)


if __name__ == "__main__":
    # Type the password (or let send-to-nas.sh pipe it in) and get its hash. --settings gives all .env needs.
    import getpass
    if "--settings" in sys.argv:
        import secrets
        user, password = input("Username: ").strip(), getpass.getpass("Password (12 characters or more): ")
        if not user or len(password) < 12 or password != getpass.getpass("The same password again: "):
            sys.exit("It needs a username, and the same password twice, at least 12 characters long. Try again.")
        print(f"\nPut these in .env:\n\nSECRET_KEY={secrets.token_hex(32)}\nLOGIN_USER={user}\n"
              f"LOGIN_PASSWORD_HASH={hash_password(password)}")
        sys.exit()
    print(hash_password(getpass.getpass("Password: ") if sys.stdin.isatty() else sys.stdin.readline().rstrip("\n")))
