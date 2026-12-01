"""Write an encrypted Trading 212 snapshot for the hosted SD Desk page.

The script reads the account with server.fetch_t212_snapshot(), encrypts the JSON with
AES-256-GCM, and writes public/data/t212.enc.json. The key comes from SD_DESK_VIEW_PASSWORD
through PBKDF2-SHA256 (600,000 iterations, random 16-byte salt per run). The browser
decrypts the file with WebCrypto after the viewer types the same password.

The output file is in .gitignore. The workflows only put it into the Pages artifact, so git
history never keeps a copy.

The script never prints balances. If the password or the T212 keys are missing, or the API
call fails, it prints a warning and exits 0 so the price deploy still runs.

Usage: python3 scripts/publish_t212.py [--out PATH]
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

ITERATIONS = 600_000
MIN_PASSWORD = 12


def b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def encrypt(payload: dict, password: str, iterations: int = ITERATIONS) -> dict:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    import hashlib

    salt = os.urandom(16)
    iv = os.urandom(12)
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations, dklen=32)
    plain = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    ct = AESGCM(key).encrypt(iv, plain, None)  # ciphertext followed by the 16-byte tag
    return {
        "v": 1,
        "alg": "AES-256-GCM",
        "kdf": "PBKDF2-SHA256",
        "iter": iterations,
        "salt": b64(salt),
        "iv": b64(iv),
        "ct": b64(ct),
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def warn(msg: str) -> None:
    print(f"::warning::publish_t212: {msg}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "public" / "data" / "t212.enc.json"))
    args = ap.parse_args()

    password = os.environ.get("SD_DESK_VIEW_PASSWORD", "")
    if not password:
        warn("SD_DESK_VIEW_PASSWORD is not set. No encrypted snapshot written.")
        return 0
    if len(password) < MIN_PASSWORD:
        warn(f"SD_DESK_VIEW_PASSWORD is shorter than {MIN_PASSWORD} characters. No snapshot written.")
        return 0
    if not (os.environ.get("T212_KEY_ID") and os.environ.get("T212_SECRET")):
        warn("T212_KEY_ID or T212_SECRET is not set. No snapshot written.")
        return 0

    import server

    try:
        snap = server.fetch_t212_snapshot()
    except Exception as exc:  # never print the message body, it can echo account data
        warn(f"Trading 212 fetch failed ({type(exc).__name__}). No snapshot written.")
        return 0

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(encrypt(snap, password)), encoding="utf-8")
    print(f"publish_t212: wrote {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out} "
          f"({snap.get('position_count', 0)} positions)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
