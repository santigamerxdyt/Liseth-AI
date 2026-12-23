"""
LISETH Secure File Transfer (Phase 9).
Chunked, resumable, zlib-compressible, SHA-256 verified file transfers with strict
path sanitization, non-overwrite versioning, extension filtering, and zero partial completion claims.
"""
from __future__ import annotations

import base64
import hashlib
import os
import re
import uuid
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import settings
from app.network.store import NetworkStore, utc_now_iso

BLOCKED_EXTENSIONS = {
    ".exe", ".bat", ".cmd", ".ps1", ".vbs", ".scr", ".dll", ".sys", ".msi",
    ".env", ".pem", ".key", ".pfx", ".db", ".sqlite", ".sqlite3", ".dpapi",
}

SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _safe_filename(raw_name: str) -> str:
    base = Path(str(raw_name or "").replace("\\", "/")).name
    if not base or base in (".", ".."):
        raise ValueError("Nombre de archivo inválido.")
    cleaned = SAFE_NAME_RE.sub("_", base).strip("._") or "archivo"
    stem, ext = os.path.splitext(cleaned)
    ext_low = ext.lower()
    if ext_low in BLOCKED_EXTENSIONS or cleaned.lower().startswith(".env"):
        raise PermissionError(f"Extensión bloqueada por seguridad: {ext_low or cleaned}")
    if os.path.isreserved(stem):
        cleaned = f"file_{cleaned}"
    return cleaned[:120]


class SecureFileTransferManager:
    """Manages chunked, resumable, integrity-verified transfers inside controlled folders."""

    def __init__(
        self,
        store: NetworkStore,
        *,
        staging_dir: Optional[Path] = None,
        output_dir: Optional[Path] = None,
    ):
        self.store = store
        self.staging_dir = Path(staging_dir) if staging_dir else (settings.DATA_DIR / "network_transfers")
        self.output_dir = Path(output_dir) if output_dir else (settings.ARCHIVOS_CREADOS_DIR / "red_recibidos")
        self.staging_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def init_transfer(
        self,
        *,
        filename: str,
        total_size: int,
        sha256: str,
        origin_node_id: str,
        target_node_id: str,
        workspace_id: str = "default",
        chunk_size: Optional[int] = None,
        compressed: bool = False,
        overwrite: bool = False,
        explicit_approval: bool = False,
        direction: str = "incoming",
    ) -> Dict[str, Any]:
        cfg = self.store.get_config()
        max_bytes = int(cfg.get("max_transfer_bytes", 25 * 1024 * 1024))
        if total_size < 0 or total_size > max_bytes:
            raise ValueError(f"Tamaño inválido o superior al límite permitido ({max_bytes} bytes).")
        clean_name = _safe_filename(filename)
        digest = (sha256 or "").strip().lower()
        if len(digest) != 64 or not all(c in "0123456789abcdef" for c in digest):
            raise ValueError("Se requiere SHA-256 hexadecimal de 64 caracteres.")
        if overwrite and not explicit_approval:
            raise PermissionError("Sobrescribir un archivo existente requiere aprobación explícita del propietario.")
        c_size = max(1024, min(int(chunk_size or cfg.get("transfer_chunk_bytes", 256 * 1024)), 2 * 1024 * 1024))
        total_chunks = max(1, (total_size + c_size - 1) // c_size) if total_size > 0 else 1
        tid = f"xfer_{uuid.uuid4().hex[:12]}"
        (self.staging_dir / tid).mkdir(parents=True, exist_ok=True)
        now = utc_now_iso()
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "INSERT INTO net_transfers("
                    "transfer_id, filename, sha256, total_size, chunk_size, total_chunks, compressed, "
                    "direction, origin_node_id, target_node_id, workspace_id, overwrite, version, status, created_at, updated_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'pending', ?, ?)",
                    (
                        tid, clean_name, digest, int(total_size), c_size, total_chunks,
                        1 if compressed else 0, direction, origin_node_id, target_node_id,
                        workspace_id, 1 if overwrite else 0, now, now,
                    ),
                )
                conn.commit()
        return self.get_status(tid)

    def write_chunk(
        self,
        transfer_id: str,
        chunk_index: int,
        data_b64: str,
        expected_chunk_sha256: Optional[str] = None,
    ) -> Dict[str, Any]:
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT * FROM net_transfers WHERE transfer_id = ?", (transfer_id,)).fetchone()
                if not row:
                    raise ValueError("Transferencia no encontrada.")
                if row["status"] in ("completed", "cancelled", "failed"):
                    raise ValueError(f"La transferencia no acepta bloques (estado={row['status']}).")
                idx = int(chunk_index)
                if idx < 0 or idx >= int(row["total_chunks"]):
                    raise ValueError("Índice de bloque fuera de rango.")
                raw = base64.b64decode(data_b64.encode("ascii"), validate=True)
                if row["compressed"]:
                    raw = zlib.decompress(raw)
                if len(raw) > int(row["chunk_size"]) * 2:
                    raise ValueError("Bloque excede el tamaño máximo acordado.")
                c_hash = hashlib.sha256(raw).hexdigest()
                if expected_chunk_sha256 and c_hash != expected_chunk_sha256.lower():
                    raise ValueError("SHA-256 de bloque no coincide (integridad comprometida).")
                part_path = self.staging_dir / transfer_id / f"{idx:06d}.part"
                part_path.parent.mkdir(parents=True, exist_ok=True)
                part_path.write_bytes(raw)
                now = utc_now_iso()
                conn.execute(
                    "INSERT INTO net_transfer_chunks(transfer_id, chunk_index, chunk_sha256, size_bytes, received_at) "
                    "VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(transfer_id, chunk_index) DO UPDATE SET chunk_sha256=excluded.chunk_sha256, size_bytes=excluded.size_bytes, received_at=excluded.received_at",
                    (transfer_id, idx, c_hash, len(raw), now),
                )
                conn.execute("UPDATE net_transfers SET status = 'in_progress', updated_at = ? WHERE transfer_id = ?", (now, transfer_id))
                conn.commit()
        return self.get_status(transfer_id)

    def mark_interrupted(self, transfer_id: str, reason: str = "Conexión interrumpida") -> Dict[str, Any]:
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "UPDATE net_transfers SET status = 'interrupted', error = ?, updated_at = ? "
                    "WHERE transfer_id = ? AND status IN ('pending', 'in_progress')",
                    (reason[:240], utc_now_iso(), transfer_id),
                )
                conn.commit()
        return self.get_status(transfer_id)

    def cancel(self, transfer_id: str) -> Dict[str, Any]:
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "UPDATE net_transfers SET status = 'cancelled', updated_at = ? "
                    "WHERE transfer_id = ? AND status != 'completed'",
                    (utc_now_iso(), transfer_id),
                )
                conn.commit()
        self._cleanup_staging(transfer_id)
        return self.get_status(transfer_id)

    def finalize(self, transfer_id: str) -> Dict[str, Any]:
        """Reassembles chunks, verifies exact SHA-256 & byte size, and writes versioned destination."""
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT * FROM net_transfers WHERE transfer_id = ?", (transfer_id,)).fetchone()
                if not row:
                    raise ValueError("Transferencia no encontrada.")
                if row["status"] == "completed":
                    return self.get_status(transfer_id)
                conn.execute("UPDATE net_transfers SET status = 'verifying', updated_at = ? WHERE transfer_id = ?", (utc_now_iso(), transfer_id))
                conn.commit()
                chunks = conn.execute(
                    "SELECT chunk_index FROM net_transfer_chunks WHERE transfer_id = ? ORDER BY chunk_index ASC",
                    (transfer_id,),
                ).fetchall()

        present = [int(c["chunk_index"]) for c in chunks]
        expected = list(range(int(row["total_chunks"])))
        if present != expected:
            missing = [i for i in expected if i not in set(present)]
            with self.store._lock:
                with self.store.connect() as conn:
                    conn.execute(
                        "UPDATE net_transfers SET status = 'interrupted', error = ?, updated_at = ? WHERE transfer_id = ?",
                        (f"Faltan bloques: {missing[:10]}", utc_now_iso(), transfer_id),
                    )
                    conn.commit()
            raise ValueError(f"No se puede finalizar: faltan {len(missing)} bloques.")

        ws_dir = (self.output_dir / re.sub(r"[^A-Za-z0-9_-]+", "_", row["workspace_id"])).resolve()
        if not ws_dir.is_relative_to(self.output_dir.resolve()):
            raise PermissionError("Ruta de espacio de trabajo inválida.")
        ws_dir.mkdir(parents=True, exist_ok=True)

        target = ws_dir / row["filename"]
        version = 1
        if target.exists() and not row["overwrite"]:
            stem, ext = os.path.splitext(row["filename"])
            while (ws_dir / f"{stem}_v{version}{ext}").exists():
                version += 1
            target = ws_dir / f"{stem}_v{version}{ext}"

        hasher = hashlib.sha256()
        total_written = 0
        tmp_path = target.with_suffix(target.suffix + ".tmp")
        try:
            with tmp_path.open("wb") as out:
                for idx in expected:
                    part = (self.staging_dir / transfer_id / f"{idx:06d}.part").read_bytes()
                    hasher.update(part)
                    out.write(part)
                    total_written += len(part)
            actual_sha = hasher.hexdigest()
            if actual_sha != row["sha256"] or total_written != int(row["total_size"]):
                tmp_path.unlink(missing_ok=True)
                with self.store._lock:
                    with self.store.connect() as conn:
                        conn.execute(
                            "UPDATE net_transfers SET status = 'failed', error = ?, updated_at = ? WHERE transfer_id = ?",
                            (f"Verificación SHA-256/tamaño fallida (actual={actual_sha[:12]}).", utc_now_iso(), transfer_id),
                        )
                        conn.commit()
                raise ValueError("Integridad SHA-256 o tamaño no coinciden; archivo descartado.")
            os.replace(tmp_path, target)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

        self._cleanup_staging(transfer_id)
        rel_path = target.relative_to(self.output_dir).as_posix()
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "UPDATE net_transfers SET status = 'completed', version = ?, storage_rel_path = ?, error = '', updated_at = ? WHERE transfer_id = ?",
                    (version, rel_path, utc_now_iso(), transfer_id),
                )
                conn.commit()
        return self.get_status(transfer_id)

    def _cleanup_staging(self, transfer_id: str) -> None:
        folder = self.staging_dir / transfer_id
        if not folder.exists():
            return
        for p in folder.glob("*"):
            p.unlink(missing_ok=True)
        try:
            folder.rmdir()
        except OSError:
            pass

    def get_status(self, transfer_id: str) -> Dict[str, Any]:
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT * FROM net_transfers WHERE transfer_id = ?", (transfer_id,)).fetchone()
                if not row:
                    raise ValueError("Transferencia no encontrada.")
                chunks = conn.execute(
                    "SELECT chunk_index FROM net_transfer_chunks WHERE transfer_id = ? ORDER BY chunk_index ASC",
                    (transfer_id,),
                ).fetchall()
        d = dict(row)
        d["compressed"] = bool(d["compressed"])
        d["overwrite"] = bool(d["overwrite"])
        received = [int(c["chunk_index"]) for c in chunks]
        d["received_chunks"] = received
        d["missing_chunks"] = [i for i in range(int(d["total_chunks"])) if i not in set(received)] if d["status"] != "completed" else []
        return d

    def list_transfers(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self.store._lock:
            with self.store.connect() as conn:
                rows = conn.execute("SELECT transfer_id FROM net_transfers ORDER BY updated_at DESC LIMIT ?", (max(1, min(int(limit), 200)),)).fetchall()
        return [self.get_status(r["transfer_id"]) for r in rows]
