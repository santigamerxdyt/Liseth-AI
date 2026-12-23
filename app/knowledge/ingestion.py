"""
LISETH 7.0 Knowledge Ingestion Engine (Phases 2, 3, 12).
12-step pipeline: identify -> validate -> ACL check -> extract -> normalize -> classify
-> chunk (preserving page/section) -> dedup -> extract evidence-backed entities/relations
-> index FTS5 + float32 embeddings -> register provenance -> verify integrity.
Sanitizes prompt injections and redacts secrets before indexing.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from bs4 import BeautifulSoup
from pypdf import PdfReader

from app.autonomous.security import sanitize_untrusted_content
from app.core.workspaces import workspace_path
from app.knowledge.embeddings import EmbeddingProvider
from app.knowledge.search import KnowledgeGraphEngine
from app.knowledge.store import KnowledgeStore, utc_now_iso
from app.services.memory_service import contains_sensitive_secret, redact_secrets

CHUNK_TARGET_CHARS = 900
CHUNK_OVERLAP_CHARS = 140
SUPPORTED_EXTENSIONS = {
    ".txt", ".md", ".rst", ".log", ".pdf", ".docx", ".xlsx", ".pptx",
    ".csv", ".tsv", ".json", ".yaml", ".yml", ".xml", ".html", ".htm",
    ".py", ".js", ".ts", ".jsx", ".tsx", ".css", ".sql", ".java", ".c", ".cpp",
    ".png", ".jpg", ".jpeg", ".bmp", ".tiff", ".webp", ".doc", ".xls", ".ppt",
}
CODE_EXTENSIONS = {".py", ".js", ".ts", ".jsx", ".tsx", ".css", ".sql", ".java", ".c", ".cpp"}

HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+)$")


def _extract_segments_from_file(path: Path) -> Tuple[List[Dict[str, Any]], str]:
    """Extracts structured segments [{text, page, section, is_code, symbol_name}] per format."""
    ext = path.suffix.lower()
    if ext == ".pdf":
        reader = PdfReader(str(path))
        segments: List[Dict[str, Any]] = []
        for idx, page in enumerate(reader.pages, start=1):
            txt = (page.extract_text() or "").strip()
            if txt:
                segments.append({"text": txt, "page": idx, "section": f"Página {idx}", "is_code": False})
        if not segments:
            from app.services.document_tools import extract_local
            ocr_txt = extract_local(path)
            if ocr_txt:
                segments.append({"text": ocr_txt, "page": None, "section": "OCR Local", "is_code": False})
        return segments, "pdf"

    if ext == ".docx":
        from docx import Document
        doc = Document(str(path))
        parts: List[str] = []
        current_section = "Documento"
        segments = []
        for p in doc.paragraphs:
            t = p.text.strip()
            if not t:
                continue
            if p.style and "Heading" in (p.style.name or ""):
                if parts:
                    segments.append({"text": "\n".join(parts), "page": None, "section": current_section, "is_code": False})
                    parts = []
                current_section = t[:120]
            else:
                parts.append(t)
        for tbl in doc.tables:
            for row in tbl.rows:
                row_txt = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
                if row_txt:
                    parts.append(row_txt)
        if parts:
            segments.append({"text": "\n".join(parts), "page": None, "section": current_section, "is_code": False})
        return segments, "docx"

    if ext == ".xlsx":
        from openpyxl import load_workbook
        wb = load_workbook(str(path), read_only=True, data_only=True)
        segments = []
        try:
            for sname in wb.sheetnames:
                ws = wb[sname]
                lines = []
                for row in ws.iter_rows(values_only=True):
                    vals = [str(v).strip() for v in row if v is not None and str(v).strip()]
                    if vals:
                        lines.append(" | ".join(vals))
                    if len(lines) >= 300:
                        break
                if lines:
                    segments.append({"text": "\n".join(lines), "page": None, "section": f"Hoja: {sname}", "is_code": False})
        finally:
            wb.close()
        return segments, "xlsx"

    if ext == ".pptx":
        from pptx import Presentation
        prs = Presentation(str(path))
        segments = []
        for idx, slide in enumerate(prs.slides, start=1):
            lines = []
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False):
                    t = shape.text_frame.text.strip()
                    if t:
                        lines.append(t)
            if lines:
                segments.append({"text": "\n".join(lines), "page": idx, "section": f"Diapositiva {idx}", "is_code": False})
        return segments, "pptx"

    if ext in (".html", ".htm"):
        soup = BeautifulSoup(path.read_text(encoding="utf-8", errors="replace"), "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        title = soup.title.string.strip() if soup.title and soup.title.string else "HTML"
        txt = soup.get_text(separator="\n")
        clean = "\n".join(ln.strip() for ln in txt.splitlines() if ln.strip())
        return ([{"text": clean, "page": None, "section": title[:120], "is_code": False}] if clean else []), "html"

    if ext in (".png", ".jpg", ".jpeg", ".bmp", ".tiff", ".webp", ".doc", ".xls", ".ppt"):
        from app.services.document_tools import extract_local
        txt = extract_local(path)
        return ([{"text": txt, "page": None, "section": "OCR/Legacy", "is_code": False}] if txt else []), ext.lstrip(".")

    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    if ext == ".json":
        try:
            obj = json.loads(raw)
            pretty = json.dumps(obj, ensure_ascii=False, indent=2)
            return [{"text": pretty, "page": None, "section": "JSON", "is_code": False}], "json"
        except json.JSONDecodeError:
            return [{"text": raw, "page": None, "section": "JSON (texto crudo)", "is_code": False}], "json"

    if ext in (".yaml", ".yml"):
        import yaml
        try:
            obj = yaml.safe_load(raw)
            return [{"text": json.dumps(obj, ensure_ascii=False, indent=2), "page": None, "section": "YAML", "is_code": False}], "yaml"
        except Exception:
            return [{"text": raw, "page": None, "section": "YAML", "is_code": False}], "yaml"

    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        reader = csv.reader(io.StringIO(raw), delimiter=delim)
        lines = [" | ".join(r) for _, r in zip(range(500), reader)]
        return ([{"text": "\n".join(lines), "page": None, "section": "Tabla CSV", "is_code": False}] if lines else []), ext.lstrip(".")

    if ext == ".md":
        return _split_markdown_sections(raw), "md"

    is_code = ext in CODE_EXTENSIONS
    return ([{"text": raw, "page": None, "section": path.name if is_code else "Texto", "is_code": is_code}] if raw.strip() else []), ext.lstrip(".") or "txt"


def _split_markdown_sections(text: str) -> List[Dict[str, Any]]:
    sections: List[Dict[str, Any]] = []
    current_heading = "Introducción"
    buf: List[str] = []
    for line in text.splitlines():
        m = HEADING_RE.match(line)
        if m:
            if buf:
                joined = "\n".join(buf).strip()
                if joined:
                    sections.append({"text": joined, "page": None, "section": current_heading, "is_code": False})
                buf = []
            current_heading = m.group(2).strip()[:120]
        else:
            buf.append(line)
    if buf:
        joined = "\n".join(buf).strip()
        if joined:
            sections.append({"text": joined, "page": None, "section": current_heading, "is_code": False})
    return sections


def chunk_segments(segments: List[Dict[str, Any]], target_chars: int = CHUNK_TARGET_CHARS, overlap: int = CHUNK_OVERLAP_CHARS) -> List[Dict[str, Any]]:
    """Splits normalized segments into overlapping chunks retaining exact page & section provenance."""
    chunks: List[Dict[str, Any]] = []
    for seg in segments:
        txt = (seg.get("text") or "").strip()
        if not txt:
            continue
        if len(txt) <= target_chars:
            chunks.append({
                "text": txt,
                "page": seg.get("page"),
                "section": seg.get("section", ""),
                "is_code": bool(seg.get("is_code")),
                "symbol_name": seg.get("symbol_name", ""),
            })
            continue
        step = max(200, target_chars - overlap)
        pos = 0
        while pos < len(txt):
            end = min(len(txt), pos + target_chars)
            piece = txt[pos:end].strip()
            if piece:
                chunks.append({
                    "text": piece,
                    "page": seg.get("page"),
                    "section": seg.get("section", ""),
                    "is_code": bool(seg.get("is_code")),
                    "symbol_name": seg.get("symbol_name", ""),
                })
            if end >= len(txt):
                break
            pos += step
    return chunks


class KnowledgeIngestionEngine:
    """Executes the full 12-stage ingestion pipeline with dedup, ACL, sanitization, and provenance."""

    def __init__(self, store: KnowledgeStore, embedder: EmbeddingProvider, graph: KnowledgeGraphEngine):
        self.store = store
        self.embedder = embedder
        self.graph = graph

    def ingest_text(
        self,
        *,
        name: str,
        text: str,
        kb_id: str = "kb_default",
        owner_id: str = "owner",
        workspace_id: str = "default",
        project_id: str = "",
        fmt: str = "txt",
        source_type: str = "manual",
        source_uri: str = "unknown",
        modified_at: str = "unknown",
        is_shared: bool = False,
        allowed_users: Optional[List[str]] = None,
        segments_override: Optional[List[Dict[str, Any]]] = None,
        extract_graph: bool = True,
        supersedes_doc_id: Optional[str] = None,
        size_bytes: Optional[int] = None,
    ) -> Dict[str, Any]:
        raw_text = text or ""
        if not raw_text.strip() and not segments_override:
            raise ValueError("El contenido está vacío.")

        # 1. Secret redaction & prompt-injection defense (Phase 12)
        had_secret = contains_sensitive_secret(raw_text)
        clean_full = redact_secrets(raw_text)
        san = sanitize_untrusted_content(clean_full)
        content_hash = hashlib.sha256(san["text"].encode("utf-8")).hexdigest()

        # 2. Check dedup / incremental unchanged skip
        with self.store._lock:
            with self.store.connect() as conn:
                existing = conn.execute(
                    "SELECT doc_id, version, chunk_count FROM kb_documents WHERE kb_id=? AND owner_id=? AND content_hash=? AND deleted=0",
                    (kb_id, owner_id, content_hash),
                ).fetchone()
                if existing and not supersedes_doc_id:
                    return {
                        "ok": True,
                        "deduplicated": True,
                        "doc_id": existing["doc_id"],
                        "version": int(existing["version"]),
                        "chunks": int(existing["chunk_count"]),
                        "injection_detected": san["injection_detected"],
                    }

        # 3. Prepare segments & chunks
        if segments_override is not None:
            norm_segs = []
            inj_flag = san["injection_detected"]
            sec_flag = had_secret
            for s in segments_override:
                s_raw = s.get("text", "")
                if contains_sensitive_secret(s_raw):
                    sec_flag = True
                s_clean = sanitize_untrusted_content(redact_secrets(s_raw))
                if s_clean["injection_detected"]:
                    inj_flag = True
                norm_segs.append({**s, "text": s_clean["text"]})
            chunks = chunk_segments(norm_segs)
            san["injection_detected"] = inj_flag
            had_secret = sec_flag
        elif fmt == "md":
            chunks = chunk_segments(_split_markdown_sections(san["text"]))
        else:
            chunks = chunk_segments([{"text": san["text"], "page": None, "section": name[:80], "is_code": fmt in {e.lstrip(".") for e in CODE_EXTENSIONS}}])

        doc_id = f"doc_{uuid.uuid4().hex[:12]}"
        now = utc_now_iso()
        version = 1
        provenance = {
            "source_type": source_type,
            "source_uri": source_uri or "unknown",
            "untrusted_content": True,
            "injection_detected": san["injection_detected"],
            "injection_patterns": san["patterns_matched"],
            "secrets_redacted": had_secret,
            "embedder_model": self.embedder.model_id,
            "ingested_at": now,
        }

        vectors = self.embedder.embed_batch([c["text"] for c in chunks]) if chunks else []
        chunk_rows = []
        with self.store._lock:
            with self.store.connect() as conn:
                if supersedes_doc_id:
                    old = conn.execute("SELECT version FROM kb_documents WHERE doc_id=?", (supersedes_doc_id,)).fetchone()
                    if old:
                        version = int(old["version"]) + 1
                    conn.execute(
                        "UPDATE kb_documents SET is_current=0, superseded_by=? WHERE doc_id=? AND owner_id=?",
                        (doc_id, supersedes_doc_id, owner_id),
                    )
                conn.execute(
                    "INSERT INTO kb_documents("
                    "doc_id, kb_id, name, fmt, owner_id, workspace_id, project_id, source_type, source_uri, "
                    "allowed_users_json, is_shared, version, content_hash, status, modified_at, ingested_at, "
                    "provenance_json, is_current, deleted, size_bytes, chunk_count"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'indexed', ?, ?, ?, 1, 0, ?, ?)",
                    (
                        doc_id, kb_id, name[:180], fmt[:20], owner_id, workspace_id, project_id,
                        source_type, source_uri[:300], json.dumps(allowed_users or []),
                        1 if is_shared else 0, version, content_hash, modified_at or "unknown",
                        now, json.dumps(provenance, ensure_ascii=False),
                        int(size_bytes if size_bytes is not None else len(raw_text.encode("utf-8"))),
                        len(chunks),
                    ),
                )
                for idx, (c, vec) in enumerate(zip(chunks, vectors)):
                    cid = f"chk_{uuid.uuid4().hex[:12]}"
                    c_hash = hashlib.sha256(c["text"].encode("utf-8")).hexdigest()[:24]
                    tok_est = max(1, len(c["text"]) // 4)
                    conn.execute(
                        "INSERT INTO kb_chunks("
                        "chunk_id, doc_id, kb_id, owner_id, workspace_id, project_id, chunk_index, "
                        "section, page, content, content_hash, token_estimate, is_code, symbol_name, created_at"
                        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            cid, doc_id, kb_id, owner_id, workspace_id, project_id, idx,
                            c["section"][:120], c["page"], c["text"], c_hash, tok_est,
                            1 if c["is_code"] else 0, c["symbol_name"][:120], now,
                        ),
                    )
                    conn.execute(
                        "INSERT INTO kb_chunks_fts(chunk_id, doc_id, kb_id, owner_id, project_id, content, symbol_name, section) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (cid, doc_id, kb_id, owner_id, project_id, c["text"], c["symbol_name"], c["section"]),
                    )
                    conn.execute(
                        "INSERT INTO kb_embeddings(chunk_id, model, dim, vector_blob, updated_at) VALUES (?, ?, ?, ?, ?)",
                        (cid, self.embedder.model_id, self.embedder.dim, self.embedder.to_blob(vec), now),
                    )
                    chunk_rows.append({"chunk_id": cid, **c})
                conn.commit()

        # 4. Extract evidence-backed entities & relations into Knowledge Graph
        extracted_relations = 0
        if extract_graph:
            for ch in chunk_rows:
                extracted_relations += self.graph.extract_from_chunk(
                    kb_id=kb_id,
                    owner_id=owner_id,
                    workspace_id=workspace_id,
                    project_id=project_id,
                    doc_id=doc_id,
                    doc_name=name,
                    chunk_id=ch["chunk_id"],
                    text=ch["text"],
                )

        return {
            "ok": True,
            "deduplicated": False,
            "doc_id": doc_id,
            "version": version,
            "content_hash": content_hash,
            "chunks": len(chunk_rows),
            "relations_extracted": extracted_relations,
            "injection_detected": san["injection_detected"],
            "secrets_redacted": had_secret,
            "embedder_model": self.embedder.model_id,
        }

    def ingest_file(
        self,
        file_path: str | Path,
        *,
        kb_id: str = "kb_default",
        owner_id: str = "owner",
        workspace_id: str = "default",
        project_id: str = "",
        is_shared: bool = False,
        allowed_users: Optional[List[str]] = None,
        validate_workspace: bool = True,
    ) -> Dict[str, Any]:
        raw_p = Path(file_path)
        resolved = workspace_path(raw_p, write=False) if validate_workspace else raw_p.resolve()
        if not resolved.exists() or not resolved.is_file():
            raise FileNotFoundError(f"Archivo no encontrado: {file_path}")
        ext = resolved.suffix.lower()
        if ext not in SUPPORTED_EXTENSIONS:
            raise ValueError(f"Formato '{ext}' no soportado para ingestión automática.")
        stat = resolved.stat()
        if stat.st_size > 25 * 1024 * 1024:
            raise ValueError("El archivo supera el límite de 25 MiB.")
        segments, fmt = _extract_segments_from_file(resolved)
        if not segments:
            raise ValueError("No se pudo extraer texto legible del documento.")
        combined = "\n\n".join(s["text"] for s in segments)
        from datetime import datetime, timezone
        mod_iso = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(timespec="seconds")
        return self.ingest_text(
            name=resolved.name,
            text=combined,
            kb_id=kb_id,
            owner_id=owner_id,
            workspace_id=workspace_id,
            project_id=project_id,
            fmt=fmt,
            source_type="file",
            source_uri=str(resolved),
            modified_at=mod_iso,
            is_shared=is_shared,
            allowed_users=allowed_users,
            segments_override=segments,
            size_bytes=stat.st_size,
        )

    def delete_document(self, doc_id: str, owner_id: str = "owner") -> Dict[str, Any]:
        """Cascades removal cleanly across docs, chunks, FTS5, vectors, symbols, and graph edges."""
        with self.store._lock:
            with self.store.connect() as conn:
                doc = conn.execute("SELECT owner_id FROM kb_documents WHERE doc_id = ?", (doc_id,)).fetchone()
                if not doc:
                    raise ValueError("Documento no encontrado.")
                if doc["owner_id"] != owner_id and owner_id != "owner":
                    raise PermissionError("No puedes eliminar documentos de otro usuario.")
                chunk_ids = [r["chunk_id"] for r in conn.execute("SELECT chunk_id FROM kb_chunks WHERE doc_id=?", (doc_id,)).fetchall()]
                for cid in chunk_ids:
                    conn.execute("DELETE FROM kb_chunks_fts WHERE chunk_id=?", (cid,))
                    conn.execute("DELETE FROM kb_embeddings WHERE chunk_id=?", (cid,))
                conn.execute("DELETE FROM kb_chunks WHERE doc_id=?", (doc_id,))
                conn.execute("DELETE FROM kb_code_symbols WHERE doc_id=?", (doc_id,))
                conn.execute("DELETE FROM kb_relations WHERE doc_id=?", (doc_id,))
                conn.execute("DELETE FROM kb_contradictions WHERE doc_a_id=? OR doc_b_id=?", (doc_id, doc_id))
                conn.execute("UPDATE kb_documents SET deleted=1, is_current=0, status='deleted' WHERE doc_id=?", (doc_id,))
                conn.commit()
        return {"ok": True, "doc_id": doc_id, "deleted": True, "chunks_removed": len(chunk_ids)}

    def reindex_stale_embeddings(self, kb_id: Optional[str] = None) -> Dict[str, Any]:
        """Re-embeds only chunks whose stored model_id differs from the active embedder."""
        now = utc_now_iso()
        with self.store._lock:
            with self.store.connect() as conn:
                if kb_id:
                    rows = conn.execute(
                        "SELECT c.chunk_id, c.content FROM kb_chunks c "
                        "LEFT JOIN kb_embeddings e ON c.chunk_id=e.chunk_id "
                        "WHERE c.kb_id=? AND (e.model IS NULL OR e.model!=?)",
                        (kb_id, self.embedder.model_id),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT c.chunk_id, c.content FROM kb_chunks c "
                        "LEFT JOIN kb_embeddings e ON c.chunk_id=e.chunk_id "
                        "WHERE (e.model IS NULL OR e.model!=?)",
                        (self.embedder.model_id,),
                    ).fetchall()
                for r in rows:
                    vec = self.embedder.embed(r["content"])
                    conn.execute(
                        "INSERT INTO kb_embeddings(chunk_id, model, dim, vector_blob, updated_at) VALUES (?, ?, ?, ?, ?) "
                        "ON CONFLICT(chunk_id) DO UPDATE SET model=excluded.model, dim=excluded.dim, vector_blob=excluded.vector_blob, updated_at=excluded.updated_at",
                        (r["chunk_id"], self.embedder.model_id, self.embedder.dim, self.embedder.to_blob(vec), now),
                    )
                conn.commit()
        return {"ok": True, "reindexed": len(rows), "model": self.embedder.model_id}
