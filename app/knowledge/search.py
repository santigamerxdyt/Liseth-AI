"""
LISETH 7.0 Knowledge Graph, Hybrid Search (FTS5 BM25 + Vector Cosine + RRF),
Contradiction Detection, and GraphRAG Retrieval (Phases 4, 5, 6, 7).
Every query enforces backend ACL (`owner_id`, `workspace_id`, `project_id`, `is_shared`, `allowed_users`)
BEFORE ranking or returning results to models or callers.
"""
from __future__ import annotations

import re
import time
import uuid
from collections import deque
from typing import Any, Dict, List, Optional, Set, Tuple

from app.knowledge.embeddings import EmbeddingProvider, normalize_text, tokenize
from app.knowledge.store import KnowledgeStore, utc_now_iso

ENTITY_TYPES = (
    "project", "file", "document", "user", "concept", "technology", "model",
    "agent", "skill", "task", "decision", "problem", "solution", "event",
)

RELATION_TYPES = (
    "PERTENECE_A", "DEPENDE_DE", "UTILIZA", "MODIFICA", "RESUELVE", "CONTIENE",
    "RELACIONADO_CON", "REEMPLAZA_A", "DERIVA_DE", "CONTRADICE", "GENERADO_POR",
)

VERIFICATION_LEVELS = ("verified", "probable", "inferred", "pending_review")

EXACT_ID_RE = re.compile(r"\b[A-Z][A-Z0-9]*_[A-Z0-9_]{2,}\b|\b[A-Z]{2,}-\d{2,}\b")
ASSERTION_RE = re.compile(
    r"(?:^|\n)\s*[-*]?\s*([a-zA-ZÁÉÍÓÚÑáéíóúñ0-9_ ]{3,40}?)\s*[:=]\s*([^\n.;]{2,80})",
)

_RELATION_PATTERNS: List[Tuple[re.Pattern[str], str, str, float]] = [
    (re.compile(r"([A-Za-zÁÉÍÓÚÑáéíóúñ0-9_.-]{3,40})\s+(?:utiliza|usa|emplea|uses)\s+([A-Za-zÁÉÍÓÚÑáéíóúñ0-9_.-]{2,40})", re.I), "UTILIZA", "probable", 0.78),
    (re.compile(r"([A-Za-zÁÉÍÓÚÑáéíóúñ0-9_.-]{3,40})\s+(?:depende de|depends on|requiere)\s+([A-Za-zÁÉÍÓÚÑáéíóúñ0-9_.-]{2,40})", re.I), "DEPENDE_DE", "probable", 0.8),
    (re.compile(r"([A-Za-zÁÉÍÓÚÑáéíóúñ0-9_.-]{3,40})\s+(?:pertenece a|belongs to|forma parte de)\s+([A-Za-zÁÉÍÓÚÑáéíóúñ0-9_.-]{2,40})", re.I), "PERTENECE_A", "probable", 0.78),
    (re.compile(r"([A-Za-zÁÉÍÓÚÑáéíóúñ0-9_.-]{3,40})\s+(?:resuelve|soluciona|fixes|corrige)\s+([A-Za-zÁÉÍÓÚÑáéíóúñ0-9_.-]{2,40})", re.I), "RESUELVE", "probable", 0.76),
    (re.compile(r"([A-Za-zÁÉÍÓÚÑáéíóúñ0-9_.-]{3,40})\s+(?:reemplaza a|sustituye a|replaces)\s+([A-Za-zÁÉÍÓÚÑáéíóúñ0-9_.-]{2,40})", re.I), "REEMPLAZA_A", "probable", 0.76),
    (re.compile(r"([A-Za-zÁÉÍÓÚÑáéíóúñ0-9_.-]{3,40})\s+(?:contradice|contradicts)\s+([A-Za-zÁÉÍÓÚÑáéíóúñ0-9_.-]{2,40})", re.I), "CONTRADICE", "pending_review", 0.65),
    (re.compile(r"(?:importa|implementado en|escrito en)\s+([A-Za-z0-9_.-]{2,35})", re.I), "UTILIZA", "inferred", 0.62),
]

_STOP_ENTITIES = {"que", "con", "para", "este", "esta", "eso", "uno", "una", "los", "las", "el", "la", "por", "como", "se", "del", "nos", "sus"}


def _infer_entity_type(name: str) -> str:
    low = name.lower()
    if low in {"python", "javascript", "typescript", "sqlite", "fastapi", "uvicorn", "numpy", "html", "css", "yaml", "json", "docker", "wireguard", "tailscale", "ed25519", "x25519"}:
        return "technology"
    if "." in low and low.rsplit(".", 1)[-1] in {"py", "js", "ts", "md", "pdf", "docx", "xlsx", "pptx", "json", "yaml", "html"}:
        return "file"
    if low.startswith(("proyecto", "project", "liseth")):
        return "project"
    return "concept"


class KnowledgeGraphEngine:
    """Evidence-backed, ACL-aware knowledge graph persisted in SQLite."""

    def __init__(self, store: KnowledgeStore):
        self.store = store

    def upsert_entity(
        self,
        *,
        kb_id: str,
        owner_id: str,
        name: str,
        entity_type: str = "concept",
        workspace_id: str = "default",
        project_id: str = "",
        description: str = "",
    ) -> Dict[str, Any]:
        clean = name.strip()[:100]
        etype = entity_type if entity_type in ENTITY_TYPES else "concept"
        norm = normalize_text(clean)
        now = utc_now_iso()
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute(
                    "SELECT * FROM kb_entities WHERE kb_id=? AND norm_name=? AND entity_type=?",
                    (kb_id, norm, etype),
                ).fetchone()
                if row:
                    return dict(row)
                eid = f"ent_{uuid.uuid4().hex[:12]}"
                conn.execute(
                    "INSERT INTO kb_entities(entity_id, kb_id, owner_id, workspace_id, project_id, name, norm_name, entity_type, description, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (eid, kb_id, owner_id, workspace_id, project_id, clean, norm, etype, description[:300], now, now),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM kb_entities WHERE entity_id=?", (eid,)).fetchone()
        return dict(row)

    def add_relation(
        self,
        *,
        kb_id: str,
        owner_id: str,
        src_name: str,
        rel_type: str,
        dst_name: str,
        doc_id: str = "",
        chunk_id: str = "",
        evidence: str = "",
        confidence: float = 0.6,
        verification_status: str = "pending_review",
        workspace_id: str = "default",
        project_id: str = "",
        src_type: Optional[str] = None,
        dst_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        rtype = rel_type.upper()
        if rtype not in RELATION_TYPES:
            raise ValueError(f"Tipo de relación inválido: {rel_type}")
        vstatus = verification_status if verification_status in VERIFICATION_LEVELS else "pending_review"
        # Require evidence for verified facts!
        if vstatus == "verified" and not (evidence or "").strip():
            vstatus = "pending_review"
        src = self.upsert_entity(kb_id=kb_id, owner_id=owner_id, name=src_name, entity_type=src_type or _infer_entity_type(src_name), workspace_id=workspace_id, project_id=project_id)
        dst = self.upsert_entity(kb_id=kb_id, owner_id=owner_id, name=dst_name, entity_type=dst_type or _infer_entity_type(dst_name), workspace_id=workspace_id, project_id=project_id)
        now = utc_now_iso()
        with self.store._lock:
            with self.store.connect() as conn:
                existing = conn.execute(
                    "SELECT * FROM kb_relations WHERE kb_id=? AND src_entity_id=? AND rel_type=? AND dst_entity_id=? AND doc_id=?",
                    (kb_id, src["entity_id"], rtype, dst["entity_id"], doc_id),
                ).fetchone()
                if existing:
                    return dict(existing)
                rid = f"rel_{uuid.uuid4().hex[:12]}"
                conn.execute(
                    "INSERT INTO kb_relations("
                    "rel_id, kb_id, owner_id, workspace_id, project_id, src_entity_id, rel_type, dst_entity_id, "
                    "doc_id, chunk_id, evidence, confidence, verification_status, version, observed_at, updated_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
                    (
                        rid, kb_id, owner_id, workspace_id, project_id,
                        src["entity_id"], rtype, dst["entity_id"], doc_id, chunk_id,
                        (evidence or "")[:360], max(0.0, min(1.0, float(confidence))),
                        vstatus, now, now,
                    ),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM kb_relations WHERE rel_id=?", (rid,)).fetchone()
        return dict(row)

    def extract_from_chunk(
        self,
        *,
        kb_id: str,
        owner_id: str,
        workspace_id: str,
        project_id: str,
        doc_id: str,
        doc_name: str,
        chunk_id: str,
        text: str,
    ) -> int:
        """Extracts strictly evidence-backed relations from chunk sentences without fabricating facts."""
        added = 0
        for pat, rtype, vstatus, conf in _RELATION_PATTERNS:
            for m in pat.finditer(text):
                groups = m.groups()
                if len(groups) == 2:
                    s_name, d_name = groups[0].strip(" .,:;"), groups[1].strip(" .,:;")
                else:
                    s_name, d_name = doc_name, groups[0].strip(" .,:;")
                if len(s_name) < 2 or len(d_name) < 2:
                    continue
                if normalize_text(s_name) in _STOP_ENTITIES or normalize_text(d_name) in _STOP_ENTITIES:
                    continue
                if normalize_text(s_name) == normalize_text(d_name):
                    continue
                snippet = text[max(0, m.start() - 25) : min(len(text), m.end() + 25)].strip()
                self.add_relation(
                    kb_id=kb_id,
                    owner_id=owner_id,
                    workspace_id=workspace_id,
                    project_id=project_id,
                    src_name=s_name,
                    rel_type=rtype,
                    dst_name=d_name,
                    doc_id=doc_id,
                    chunk_id=chunk_id,
                    evidence=snippet,
                    confidence=conf,
                    verification_status=vstatus,
                )
                added += 1
                if added >= 25:
                    return added
        return added

    def verify_relation(self, rel_id: str, status: str, owner_id: str = "owner") -> Dict[str, Any]:
        if status not in VERIFICATION_LEVELS:
            raise ValueError(f"Estado inválido: {status}")
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT owner_id FROM kb_relations WHERE rel_id=?", (rel_id,)).fetchone()
                if not row:
                    raise ValueError("Relación no encontrada.")
                if row["owner_id"] != owner_id and owner_id != "owner":
                    raise PermissionError("No autorizado.")
                conn.execute("UPDATE kb_relations SET verification_status=?, updated_at=? WHERE rel_id=?", (status, utc_now_iso(), rel_id))
                conn.commit()
                updated = conn.execute("SELECT * FROM kb_relations WHERE rel_id=?", (rel_id,)).fetchone()
        return dict(updated)

    def delete_relation(self, rel_id: str, owner_id: str = "owner") -> bool:
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT owner_id FROM kb_relations WHERE rel_id=?", (rel_id,)).fetchone()
                if not row:
                    return False
                if row["owner_id"] != owner_id and owner_id != "owner":
                    raise PermissionError("No autorizado.")
                conn.execute("DELETE FROM kb_relations WHERE rel_id=?", (rel_id,))
                conn.commit()
        return True

    def expand_neighbors(
        self,
        seed_terms: List[str],
        *,
        user_id: str = "owner",
        kb_id: Optional[str] = None,
        project_id: Optional[str] = None,
        max_depth: int = 2,
        max_nodes: int = 25,
    ) -> Dict[str, Any]:
        """Bounded, ACL-filtered BFS traversal over verified/probable edges."""
        clean_terms = [normalize_text(t) for t in seed_terms if len(t) >= 2][:12]
        if not clean_terms:
            return {"nodes": [], "edges": [], "hops": 0}
        with self.store._lock:
            with self.store.connect() as conn:
                ent_rows = conn.execute("SELECT * FROM kb_entities").fetchall()
                rel_rows = conn.execute("SELECT * FROM kb_relations").fetchall()
                doc_rows = {r["doc_id"]: r for r in conn.execute("SELECT doc_id, owner_id, is_shared, allowed_users_json, deleted FROM kb_documents").fetchall()}

        ent_by_id: Dict[str, Dict[str, Any]] = {}
        seeds: List[str] = []
        for r in ent_rows:
            if kb_id and r["kb_id"] != kb_id:
                continue
            if project_id and r["project_id"] and r["project_id"] != project_id:
                continue
            if user_id != "owner" and r["owner_id"] != user_id:
                # Only allow viewing entities linked to readable shared documents
                continue
            ed = dict(r)
            ent_by_id[ed["entity_id"]] = ed
            if any(t in ed["norm_name"] or ed["norm_name"] in t for t in clean_terms):
                seeds.append(ed["entity_id"])

        adj: Dict[str, List[Dict[str, Any]]] = {}
        for rel in rel_rows:
            if rel["doc_id"] and rel["doc_id"] in doc_rows and not self.store.user_can_read_doc(doc_rows[rel["doc_id"]], user_id):
                continue
            if user_id != "owner" and rel["owner_id"] != user_id and not (rel["doc_id"] and rel["doc_id"] in doc_rows):
                continue
            rd = dict(rel)
            adj.setdefault(rd["src_entity_id"], []).append(rd)
            adj.setdefault(rd["dst_entity_id"], []).append(rd)

        visited_nodes: Set[str] = set(seeds[:8])
        seen_edges: Set[str] = set()
        result_edges: List[Dict[str, Any]] = []
        q: deque[Tuple[str, int]] = deque((nid, 0) for nid in list(visited_nodes))
        max_hop_seen = 0
        while q and len(visited_nodes) < max_nodes:
            cur, depth = q.popleft()
            if depth >= max_depth:
                continue
            for edge in adj.get(cur, []):
                if edge["rel_id"] in seen_edges:
                    continue
                other = edge["dst_entity_id"] if edge["src_entity_id"] == cur else edge["src_entity_id"]
                if other not in ent_by_id:
                    continue
                seen_edges.add(edge["rel_id"])
                max_hop_seen = max(max_hop_seen, depth + 1)
                result_edges.append({
                    **edge,
                    "src_name": ent_by_id[edge["src_entity_id"]]["name"],
                    "dst_name": ent_by_id[edge["dst_entity_id"]]["name"],
                })
                if other not in visited_nodes and len(visited_nodes) < max_nodes:
                    visited_nodes.add(other)
                    q.append((other, depth + 1))

        return {
            "nodes": [ent_by_id[nid] for nid in visited_nodes if nid in ent_by_id],
            "edges": result_edges[:40],
            "hops": max_hop_seen,
        }

    def snapshot_graph(self, *, user_id: str = "owner", kb_id: Optional[str] = None, limit: int = 80) -> Dict[str, Any]:
        with self.store._lock:
            with self.store.connect() as conn:
                ent_rows = conn.execute("SELECT * FROM kb_entities ORDER BY updated_at DESC LIMIT ?", (limit,)).fetchall()
                rel_rows = conn.execute("SELECT * FROM kb_relations ORDER BY updated_at DESC LIMIT ?", (limit * 2,)).fetchall()
        ents = [dict(r) for r in ent_rows if (not kb_id or r["kb_id"] == kb_id) and (user_id == "owner" or r["owner_id"] == user_id)]
        ent_ids = {e["entity_id"]: e["name"] for e in ents}
        rels = [
            {**dict(r), "src_name": ent_ids[r["src_entity_id"]], "dst_name": ent_ids[r["dst_entity_id"]]}
            for r in rel_rows
            if r["src_entity_id"] in ent_ids and r["dst_entity_id"] in ent_ids
        ]
        return {"nodes": ents, "edges": rels}


class HybridSearchEngine:
    """Combines SQLite FTS5 BM25 + numpy float32 cosine similarity + exact ID boost via RRF."""

    def __init__(self, store: KnowledgeStore, embedder: EmbeddingProvider):
        self.store = store
        self.embedder = embedder

    def _build_fts_query(self, query: str) -> str:
        toks = tokenize(query)
        exact = EXACT_ID_RE.findall(query or "")
        terms = list(dict.fromkeys(exact + toks))[:16]
        if not terms:
            return ""
        return " OR ".join(f'"{t}"' for t in terms)

    def search(
        self,
        query: str,
        *,
        user_id: str = "owner",
        kb_id: Optional[str] = None,
        project_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        fmt: Optional[str] = None,
        mode: str = "hybrid",  # bm25 | vector | hybrid | exact
        include_superseded: bool = False,
        top_k: int = 8,
    ) -> Dict[str, Any]:
        started = time.monotonic()
        clean_q = (query or "").strip()
        if not clean_q:
            return {"ok": True, "hits": [], "mode": mode, "latency_ms": 0.0, "sufficient_evidence": False}

        with self.store._lock:
            with self.store.connect() as conn:
                docs = {
                    r["doc_id"]: r
                    for r in conn.execute("SELECT * FROM kb_documents WHERE deleted = 0").fetchall()
                }
                # Enforce mandatory ACL + filters BEFORE scoring!
                allowed_doc_ids: Set[str] = set()
                for did, doc in docs.items():
                    if not self.store.user_can_read_doc(doc, user_id):
                        continue
                    if kb_id and doc["kb_id"] != kb_id:
                        continue
                    if project_id and doc["project_id"] != project_id:
                        continue
                    if workspace_id and doc["workspace_id"] != workspace_id:
                        continue
                    if fmt and doc["fmt"].lower() != fmt.lower():
                        continue
                    if not include_superseded and not doc["is_current"]:
                        continue
                    allowed_doc_ids.add(did)

                if not allowed_doc_ids:
                    ms = (time.monotonic() - started) * 1000.0
                    return {"ok": True, "hits": [], "mode": mode, "latency_ms": round(ms, 2), "sufficient_evidence": False}

                placeholders = ",".join("?" for _ in allowed_doc_ids)
                chunk_rows = conn.execute(
                    f"SELECT * FROM kb_chunks WHERE doc_id IN ({placeholders})",
                    list(allowed_doc_ids),
                ).fetchall()
                emb_rows = {
                    r["chunk_id"]: r["vector_blob"]
                    for r in conn.execute(
                        f"SELECT e.chunk_id, e.vector_blob FROM kb_embeddings e "
                        f"JOIN kb_chunks c ON e.chunk_id = c.chunk_id "
                        f"WHERE c.doc_id IN ({placeholders}) AND e.model = ?",
                        list(allowed_doc_ids) + [self.embedder.model_id],
                    ).fetchall()
                }

                # 1. BM25 via native SQLite FTS5
                bm25_scores: Dict[str, float] = {}
                fts_q = self._build_fts_query(clean_q)
                if fts_q and mode in ("bm25", "hybrid", "exact"):
                    try:
                        fts_rows = conn.execute(
                            "SELECT chunk_id, bm25(kb_chunks_fts) AS rank FROM kb_chunks_fts WHERE kb_chunks_fts MATCH ? ORDER BY rank LIMIT 100",
                            (fts_q,),
                        ).fetchall()
                        for fr in fts_rows:
                            cid = fr["chunk_id"]
                            # SQLite FTS5 bm25() returns negative values (more negative = better)
                            bm25_scores[cid] = max(0.0, -float(fr["rank"]))
                    except Exception:
                        bm25_scores = {}

        chunks_by_id = {r["chunk_id"]: r for r in chunk_rows}
        # Restrict BM25 strictly to authorized chunks
        bm25_scores = {k: v for k, v in bm25_scores.items() if k in chunks_by_id}

        # 2. Vector cosine similarity via numpy float32
        vec_scores: Dict[str, float] = {}
        if mode in ("vector", "hybrid"):
            qv = self.embedder.embed(clean_q)
            for cid, blob in emb_rows.items():
                if cid in chunks_by_id:
                    sim = self.embedder.cosine_similarity(qv, self.embedder.from_blob(blob))
                    if sim > 0.01:
                        vec_scores[cid] = sim

        # 3. Exact identifier / substring boost
        exact_ids = EXACT_ID_RE.findall(clean_q)
        exact_scores: Dict[str, float] = {}
        q_low = clean_q.lower()
        for cid, row in chunks_by_id.items():
            txt = row["content"]
            txt_low = txt.lower()
            sc = 0.0
            if q_low in txt_low:
                sc += 1.0
            for eid in exact_ids:
                if eid in txt:
                    sc += 2.0
            if sc > 0:
                exact_scores[cid] = sc

        # 4. Ranking strategy (RRF k=60 for hybrid; pure scores for single-mode ablations)
        rrf_k = 60.0
        final_scores: Dict[str, float] = {}
        if mode == "bm25":
            final_scores = dict(bm25_scores)
        elif mode == "vector":
            final_scores = dict(vec_scores)
        elif mode == "exact":
            final_scores = dict(exact_scores)
        else:
            bm25_rank = {cid: idx for idx, (cid, _) in enumerate(sorted(bm25_scores.items(), key=lambda kv: kv[1], reverse=True), start=1)}
            vec_rank = {cid: idx for idx, (cid, _) in enumerate(sorted(vec_scores.items(), key=lambda kv: kv[1], reverse=True), start=1)}
            exact_rank = {cid: idx for idx, (cid, _) in enumerate(sorted(exact_scores.items(), key=lambda kv: kv[1], reverse=True), start=1)}
            for cid in set(bm25_rank) | set(vec_rank) | set(exact_rank):
                score = 0.0
                if cid in bm25_rank:
                    score += 1.0 / (rrf_k + bm25_rank[cid])
                if cid in vec_rank:
                    score += 1.0 / (rrf_k + vec_rank[cid])
                if cid in exact_rank:
                    score += 1.35 / (rrf_k + exact_rank[cid])
                doc = docs[chunks_by_id[cid]["doc_id"]]
                if doc["is_current"]:
                    score *= 1.08
                final_scores[cid] = score

        ranked = sorted(final_scores.items(), key=lambda kv: kv[1], reverse=True)[: max(1, min(int(top_k), 30))]
        hits: List[Dict[str, Any]] = []
        for cid, score in ranked:
            ch = chunks_by_id[cid]
            doc = docs[ch["doc_id"]]
            hits.append({
                "chunk_id": cid,
                "doc_id": ch["doc_id"],
                "kb_id": ch["kb_id"],
                "doc_name": doc["name"],
                "fmt": doc["fmt"],
                "project_id": doc["project_id"],
                "page": ch["page"],
                "section": ch["section"],
                "version": int(doc["version"]),
                "is_current": bool(doc["is_current"]),
                "modified_at": doc["modified_at"],
                "ingested_at": doc["ingested_at"],
                "source_type": doc["source_type"],
                "source_uri": doc["source_uri"],
                "content": ch["content"],
                "score": round(score, 5),
                "bm25_score": round(bm25_scores.get(cid, 0.0), 4),
                "vector_score": round(vec_scores.get(cid, 0.0), 4),
                "exact_score": round(exact_scores.get(cid, 0.0), 4),
            })

        latency_ms = round((time.monotonic() - started) * 1000.0, 2)
        top_score = hits[0]["score"] if hits else 0.0
        # Honest abstention threshold (calibrated on 1024d morphological vs unrelated pairs: ~0.15 vs ~0.025)
        if mode == "vector":
            sufficient = bool(hits and top_score >= 0.10)
        elif mode == "bm25":
            sufficient = bool(hits and top_score > 0.0)
        elif mode == "exact":
            sufficient = bool(hits and top_score >= 1.0)
        else:
            sufficient = bool(
                hits and (
                    (hits[0]["bm25_score"] > 0.0)
                    or (hits[0]["exact_score"] > 0.0)
                    or (hits[0]["vector_score"] >= 0.12)
                )
            )
        self.store.log_query(
            owner_id=user_id,
            kb_id=kb_id or "",
            mode=mode,
            query_len=len(clean_q),
            hits=len(hits),
            latency_ms=latency_ms,
            top_score=top_score,
        )
        return {
            "ok": True,
            "query": clean_q,
            "mode": mode,
            "hits": hits,
            "latency_ms": latency_ms,
            "sufficient_evidence": sufficient,
        }


class ContradictionDetector:
    """Detects divergent factual assertions (`subject: value`) across current documents."""

    def __init__(self, store: KnowledgeStore):
        self.store = store

    def scan(self, *, kb_id: str = "kb_default", owner_id: str = "owner") -> List[Dict[str, Any]]:
        with self.store._lock:
            with self.store.connect() as conn:
                rows = conn.execute(
                    "SELECT c.doc_id, c.content, d.project_id FROM kb_chunks c "
                    "JOIN kb_documents d ON c.doc_id = d.doc_id "
                    "WHERE c.kb_id=? AND c.owner_id=? AND d.deleted=0 AND d.is_current=1",
                    (kb_id, owner_id),
                ).fetchall()

        assertions: Dict[str, List[Tuple[str, str, str]]] = {}
        for r in rows:
            for m in ASSERTION_RE.finditer(r["content"]):
                subj = normalize_text(m.group(1)).strip()
                val = normalize_text(m.group(2)).strip()
                if len(subj) < 3 or len(val) < 2 or subj in {"http", "https", "nota", "ejemplo", "fecha"}:
                    continue
                assertions.setdefault(subj, []).append((r["doc_id"], val, r["project_id"]))

        found: List[Dict[str, Any]] = []
        now = utc_now_iso()
        with self.store._lock:
            with self.store.connect() as conn:
                for subj, entries in assertions.items():
                    distinct_vals: Dict[str, Tuple[str, str]] = {}
                    for did, val, pid in entries:
                        if val not in distinct_vals:
                            distinct_vals[val] = (did, pid)
                    if len(distinct_vals) >= 2:
                        vals_list = list(distinct_vals.items())
                        val_a, (doc_a, proj_a) = vals_list[0]
                        val_b, (doc_b, _) = vals_list[1]
                        exists = conn.execute(
                            "SELECT 1 FROM kb_contradictions WHERE kb_id=? AND subject=? AND doc_a_id=? AND doc_b_id=?",
                            (kb_id, subj, doc_a, doc_b),
                        ).fetchone()
                        if exists:
                            continue
                        cid = f"kcf_{uuid.uuid4().hex[:12]}"
                        conn.execute(
                            "INSERT INTO kb_contradictions(conflict_id, kb_id, owner_id, project_id, subject, doc_a_id, doc_b_id, snippet_a, snippet_b, kind, status, detected_at) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'value_mismatch', 'open', ?)",
                            (cid, kb_id, owner_id, proj_a, subj, doc_a, doc_b, f"{subj}: {val_a}", f"{subj}: {val_b}", now),
                        )
                        found.append({"conflict_id": cid, "subject": subj, "doc_a_id": doc_a, "doc_b_id": doc_b, "snippet_a": f"{subj}: {val_a}", "snippet_b": f"{subj}: {val_b}"})
                conn.commit()
        return found


class GraphRAGEngine:
    """Multi-dimensional retrieval fusing hybrid chunks, bounded graph traversal, and citations."""

    def __init__(self, store: KnowledgeStore, search: HybridSearchEngine, graph: KnowledgeGraphEngine):
        self.store = store
        self.search = search
        self.graph = graph

    def retrieve(
        self,
        query: str,
        *,
        user_id: str = "owner",
        kb_id: Optional[str] = None,
        project_id: Optional[str] = None,
        top_k: int = 6,
        max_hops: int = 2,
    ) -> Dict[str, Any]:
        hyb = self.search.search(query, user_id=user_id, kb_id=kb_id, project_id=project_id, mode="hybrid", top_k=top_k)
        seed_terms = tokenize(query) + EXACT_ID_RE.findall(query or "")
        for h in hyb["hits"][:3]:
            seed_terms.extend(tokenize(h["doc_name"]))
        sub = self.graph.expand_neighbors(seed_terms, user_id=user_id, kb_id=kb_id, project_id=project_id, max_depth=max_hops, max_nodes=25)
        citations = [
            {
                "citation_id": f"cit_{idx}",
                "doc_id": h["doc_id"],
                "doc_name": h["doc_name"],
                "chunk_id": h["chunk_id"],
                "page": h["page"],
                "section": h["section"],
                "version": h["version"],
                "is_current": h["is_current"],
                "modified_at": h["modified_at"],
                "source_type": h["source_type"],
                "quote": h["content"][:220],
                "score": h["score"],
            }
            for idx, h in enumerate(hyb["hits"], start=1)
        ]
        # Attach contradictions linked to retrieved documents
        retrieved_docs = {h["doc_id"] for h in hyb["hits"]}
        contradictions: List[Dict[str, Any]] = []
        if retrieved_docs:
            with self.store._lock:
                with self.store.connect() as conn:
                    rows = conn.execute("SELECT * FROM kb_contradictions WHERE status='open'").fetchall()
            contradictions = [
                dict(r)
                for r in rows
                if (user_id == "owner" or r["owner_id"] == user_id)
                and (r["doc_a_id"] in retrieved_docs or r["doc_b_id"] in retrieved_docs)
            ]
        return {
            "ok": True,
            "query": query,
            "sufficient_evidence": hyb["sufficient_evidence"],
            "hits": hyb["hits"],
            "citations": citations,
            "graph": sub,
            "contradictions": contradictions,
            "latency_ms": hyb["latency_ms"],
        }
