"""
LISETH Secondary Node Installer & Compatibility Verifier (Phase 18).
Validates environment, generates an independent cryptographic node identity,
configures the selected node mode without downloading arbitrary internet code,
and optionally prints a pairing claim payload for approval on the primary hub.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import platform
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.network.hub import IntelligenceNetwork
from app.network.security import NODE_MODES, NODE_TYPES, PROTOCOL_VERSION


def check_compatibility() -> dict:
    py_ok = sys.version_info >= (3, 11)
    deps = {name: importlib.util.find_spec(name) is not None for name in ("cryptography", "httpx", "fastapi", "uvicorn", "psutil")}
    return {
        "python": platform.python_version(),
        "python_supported": py_ok,
        "os": f"{platform.system()} {platform.release()}",
        "dependencies": deps,
        "all_required_present": py_ok and all(deps.values()),
        "protocol_version": PROTOCOL_VERSION,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=NODE_MODES, default="compute", help="Modalidad del nodo secundario.")
    parser.add_argument("--type", dest="node_type", choices=NODE_TYPES, default="laptop", help="Tipo de dispositivo.")
    parser.add_argument("--name", default=f"Nodo-{platform.node() or 'secundario'}", help="Nombre visible del nodo.")
    parser.add_argument("--data-dir", default=str(ROOT / "data"), help="Carpeta donde guardar network.sqlite3.")
    parser.add_argument("--check-only", action="store_true", help="Solo valida compatibilidad sin crear identidad.")
    args = parser.parse_args()

    compat = check_compatibility()
    if args.check_only:
        print(json.dumps(compat, indent=2, ensure_ascii=False))
        return 0 if compat["all_required_present"] else 2

    if not compat["all_required_present"]:
        print(json.dumps({"ok": False, "error": "Faltan dependencias requeridas.", "compatibility": compat}, indent=2, ensure_ascii=False))
        return 2

    db_path = Path(args.data_dir) / "network.sqlite3"
    net = IntelligenceNetwork(db_path=db_path)
    net.store.update_config({"node_role": "node", "node_mode": args.mode, "display_name": args.name})
    ident = net.identity.public_descriptor()
    caps = net.resources.local_capabilities()
    output = {
        "ok": True,
        "compatibility": compat,
        "node_mode": args.mode,
        "node_type": args.node_type,
        "display_name": args.name,
        "db_path": str(db_path),
        "public_identity": ident,
        "capabilities": caps,
        "next_step": "Emite un código temporal en el nodo principal (Red 2.0 -> Emitir Código) y envíalo a POST /api/network/peer/pair/claim.",
    }
    print(json.dumps(output, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
