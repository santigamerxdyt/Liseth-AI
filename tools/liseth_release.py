"""Prepara y verifica candidatos locales o firma una publicación de LISETH sin subir archivos."""
import argparse
from getpass import getpass
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from app.ops.release import (
    CHANNELS, MAX_JSON, MAX_PACKAGE, build_installer, canonical, inspect_archive,
    parse_json, read_limited, require, sha, sign_release,
)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build", help="Crear un ZIP candidato nuevo, sin firma.")
    build.add_argument("output", type=Path)
    build.add_argument("--source", type=Path, default=ROOT)
    build.add_argument("--version", default="5.0.0")
    build.add_argument("--channel", choices=CHANNELS, default="beta")
    verify = commands.add_parser("verify", help="Verificar el ZIP contra una huella independiente.")
    verify.add_argument("package", type=Path)
    verify.add_argument("--sha256", required=True)
    sign = commands.add_parser("sign", help="Firmar el ZIP que superó los controles.")
    sign.add_argument("package", type=Path)
    sign.add_argument("--evidence", type=Path, required=True)
    sign.add_argument("--key", type=Path, required=True, help="Clave Ed25519 en PEM cifrado externo.")
    sign.add_argument("--critical", action="store_true", help="Marcar una actualización crítica.")
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            result = build_installer(args.source, args.output, version=args.version, channel=args.channel)
        elif args.command == "verify":
            raw = read_limited(args.package, MAX_PACKAGE)
            require(sha(raw) == args.sha256, "La huella del ZIP no coincide.")
            index, _ = inspect_archive(raw)
            result = {"version": index["version"], "channel": index["channel"], "sha256": sha(raw),
                      "files": len(index["files"])}
        else:
            from cryptography.hazmat.primitives.serialization import load_pem_private_key

            require(not args.key.resolve(strict=True).is_relative_to(ROOT),
                    "La clave privada debe estar fuera del proyecto.")
            evidence = parse_json(read_limited(args.evidence, MAX_JSON))
            pem = read_limited(args.key, MAX_JSON)
            require(pem.startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----"),
                    "La clave privada debe estar cifrada en PKCS#8.")
            key = load_pem_private_key(pem, password=getpass("Contraseña de la clave privada > ").encode())
            envelope = sign_release(args.package, evidence, key, critical=args.critical)
            result = envelope["manifest"]
            output = args.package.with_name(result["channel"] + ".json")
            with output.open("xb") as stream:
                stream.write(canonical(envelope))
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OSError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
