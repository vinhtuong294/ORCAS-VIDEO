"""Encrypt and decrypt ORCAS database backups with AES-256-GCM."""

from __future__ import annotations

import argparse
import base64
import os
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


MAGIC = b"ORCASDB1"
NONCE_SIZE = 12
KEY_SIZE = 32


def _read_key(key_path: Path) -> bytes:
    try:
        key = base64.urlsafe_b64decode(key_path.read_bytes().strip())
    except Exception as exc:
        raise ValueError(f"Unable to read encryption key from {key_path}") from exc
    if len(key) != KEY_SIZE:
        raise ValueError("Encryption key must decode to exactly 32 bytes")
    return key


def _create_key(key_path: Path) -> bytes:
    if key_path.exists():
        raise FileExistsError(f"Refusing to overwrite existing key: {key_path}")
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key = AESGCM.generate_key(bit_length=256)
    key_path.write_bytes(base64.urlsafe_b64encode(key) + b"\n")
    return key


def encrypt(input_path: Path, output_path: Path, key_path: Path, create_key: bool) -> None:
    if output_path.exists():
        raise FileExistsError(f"Refusing to overwrite existing backup: {output_path}")
    key = _create_key(key_path) if create_key else _read_key(key_path)
    nonce = os.urandom(NONCE_SIZE)
    plaintext = input_path.read_bytes()
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, MAGIC)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(MAGIC + nonce + ciphertext)


def decrypt(input_path: Path, output_path: Path, key_path: Path) -> None:
    if output_path.exists():
        raise FileExistsError(f"Refusing to overwrite existing output: {output_path}")
    payload = input_path.read_bytes()
    if not payload.startswith(MAGIC) or len(payload) <= len(MAGIC) + NONCE_SIZE:
        raise ValueError("Input is not an ORCAS encrypted database backup")
    nonce_start = len(MAGIC)
    nonce_end = nonce_start + NONCE_SIZE
    key = _read_key(key_path)
    plaintext = AESGCM(key).decrypt(
        payload[nonce_start:nonce_end],
        payload[nonce_end:],
        MAGIC,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(plaintext)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    encrypt_parser = subparsers.add_parser("encrypt")
    encrypt_parser.add_argument("--input", type=Path, required=True)
    encrypt_parser.add_argument("--output", type=Path, required=True)
    encrypt_parser.add_argument("--key-file", type=Path, required=True)
    encrypt_parser.add_argument("--create-key", action="store_true")

    decrypt_parser = subparsers.add_parser("decrypt")
    decrypt_parser.add_argument("--input", type=Path, required=True)
    decrypt_parser.add_argument("--output", type=Path, required=True)
    decrypt_parser.add_argument("--key-file", type=Path, required=True)

    args = parser.parse_args()
    if args.command == "encrypt":
        encrypt(args.input, args.output, args.key_file, args.create_key)
    else:
        decrypt(args.input, args.output, args.key_file)


if __name__ == "__main__":
    main()
