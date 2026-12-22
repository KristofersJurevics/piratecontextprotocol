"""Check the contents of an extracted kit against the included SHA-256 list."""

import hashlib
from pathlib import Path


def main():
    root = Path(__file__).resolve().parent
    records = (root / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    if not records:
        raise SystemExit("Empty checksum list")
    for record in records:
        expected, name = record.split("  ", 1)
        file = (root / name).resolve()
        if not file.is_relative_to(root) or not file.is_file():
            raise SystemExit(f"Missing package file: {name}")
        if hashlib.sha256(file.read_bytes()).hexdigest() != expected:
            raise SystemExit(f"Checksum mismatch: {name}")
    print(f"Verified {len(records)} package files.")


if __name__ == "__main__":
    main()
