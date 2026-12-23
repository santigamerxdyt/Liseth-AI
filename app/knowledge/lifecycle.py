"""
LISETH 7.0 Memory Lifecycle, Project Code Intelligence, Research Engine & IR Evaluator
(Phases 8, 9, 10, 15).
"""
from __future__ import annotations

import ast
import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.core.workspaces import workspace_path
from app.knowledge.embeddings import normalize_text
from app.knowledge.ingestion import KnowledgeIngestionEngine
from app.knowledge.search import ContradictionDetector, GraphRAGEngine, HybridSearchEngine, KnowledgeGraphEngine
from app.knowledge.store import KnowledgeStore, utc_now_iso

MEMORY_TIERS = ("working", "episodic", "semantic", "procedural", "project", "preference", "temporal")
SOURCE_QUALITY_WEIGHTS = {
    "official_docs": 1.0,
    "code": 0.95,
    "test_report": 0.92,
    "pdf": 0.85,
    "docx": 0.82,
    "md": 0.8,
    "file": 0.78,
    "manual": 0.65,
    "unverified": 0.35,
}
JS_SYMBOL_RE = re.compile(r"(?:export\s+)?(?:async\s+)?(?:function|class)\s+([A-Za-z_$][A-Za-z0-9_$]*)")
ROUTE_DECORATOR_RE = re.compile(r"\.(get|post|put|delete|patch)\(\s*['\"]([^'\"]+)['\"]")


class MemoryLifecycleManager:
    """7-tier temporal/evolutive memory with superseding history and contradiction tracking."""

    def __init__(self, store: KnowledgeStore):
        self.store = store

    def record(
        self,
        *,
        content: str,
        tier: str = "semantic",
        owner_id: str = "owner",
        workspace_id: str = "default",
        project_id: str = "",
        subject_key: str = "",
        confidence: float = 0.75,
        source_doc_id: str = "",
        ttl_seconds: Optional[int] = None,
    ) -> Dict[str, Any]:
        if tier not in MEMORY_TIERS:
            raise ValueError(f"Nivel de memoria inválido: {tier}")
        from app.services.memory_service import redact_secrets
        clean = redact_secrets((content or "").strip())
        if not clean:
            raise ValueError("El recuerdo está vacío.")
        now = utc_now_iso()
        exp = (time.time() + int(ttl_seconds)) if ttl_seconds and ttl_seconds > 0 else None
        mid = f"kmem_{uuid.uuid4().hex[:12]}"
        supersedes = None
        with self.store._lock:
            with self.store.connect() as conn:
                if subject_key:
                    prev = conn.execute(
                        "SELECT mem_id FROM kb_memories WHERE owner_id=? AND project_id=? AND subject_key=? AND status='active' ORDER BY updated_at DESC LIMIT 1",
                        (owner_id, project_id, subject_key),
                    ).fetchone()
                    if prev:
                        supersedes = prev["mem_id"]
                        conn.execute("UPDATE kb_memories SET status='superseded', updated_at=? WHERE mem_id=?", (now, supersedes))
                conn.execute(
                    "INSERT INTO kb_memories("
                    "mem_id, owner_id, workspace_id, project_id, tier, subject_key, content, "
                    "status, supersedes_id, confidence, source_doc_id, observed_at, expires_at, updated_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, ?, ?)",
                    (mid, owner_id, workspace_id, project_id, tier, subject_key[:120], clean[:2000], supersedes, max(0.0, min(1.0, float(confidence))), source_doc_id, now, exp, now),
                )
                conn.commit()
                row = conn.execute("SELECT * FROM kb_memories WHERE mem_id=?", (mid,)).fetchone()
        return dict(row)

    def recall(
        self,
        *,
        owner_id: str = "owner",
        project_id: Optional[str] = None,
        tier: Optional[str] = None,
        subject_key: Optional[str] = None,
        include_history: bool = False,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        now_ts = time.time()
        clauses = ["owner_id = ?", "status != 'deleted'"]
        params: List[Any] = [owner_id]
        if not include_history:
            clauses.append("status = 'active'")
            clauses.append("(expires_at IS NULL OR expires_at > ?)")
            params.append(now_ts)
        if project_id is not None:
            clauses.append("project_id = ?")
            params.append(project_id)
        if tier:
            clauses.append("tier = ?")
            params.append(tier)
        if subject_key:
            clauses.append("subject_key = ?")
            params.append(subject_key)
        params.append(max(1, min(int(limit), 200)))
        sql = f"SELECT * FROM kb_memories WHERE {' AND '.join(clauses)} ORDER BY observed_at DESC LIMIT ?"
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute("UPDATE kb_memories SET status='expired' WHERE status='active' AND expires_at IS NOT NULL AND expires_at <= ?", (now_ts,))
                conn.commit()
                rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def delete(self, mem_id: str, owner_id: str = "owner") -> bool:
        with self.store._lock:
            with self.store.connect() as conn:
                row = conn.execute("SELECT owner_id FROM kb_memories WHERE mem_id=?", (mem_id,)).fetchone()
                if not row:
                    return False
                if row["owner_id"] != owner_id and owner_id != "owner":
                    raise PermissionError("No autorizado.")
                conn.execute("UPDATE kb_memories SET status='deleted', updated_at=? WHERE mem_id=?", (utc_now_iso(), mem_id))
                conn.commit()
        return True


class ProjectKnowledgeEngine:
    """Structural, incremental code indexing (Python AST + JS/TS symbols + impact lookup)."""

    def __init__(self, store: KnowledgeStore, ingestion: KnowledgeIngestionEngine, graph: KnowledgeGraphEngine):
        self.store = store
        self.ingestion = ingestion
        self.graph = graph

    def index_repository(
        self,
        repo_dir: str | Path,
        *,
        project_id: str,
        kb_id: str = "kb_default",
        owner_id: str = "owner",
        max_files: int = 120,
    ) -> Dict[str, Any]:
        root = workspace_path(Path(repo_dir), write=False)
        if not root.is_dir():
            raise ValueError(f"Directorio inválido: {repo_dir}")
        indexed = 0
        skipped_unchanged = 0
        symbols_count = 0
        seen_uris = set()
        now = utc_now_iso()

        with self.store._lock:
            with self.store.connect() as conn:
                prev_docs = {
                    r["source_uri"]: (r["doc_id"], r["content_hash"])
                    for r in conn.execute(
                        "SELECT doc_id, source_uri, content_hash FROM kb_documents WHERE kb_id=? AND project_id=? AND owner_id=? AND source_type='code' AND deleted=0",
                        (kb_id, project_id, owner_id),
                    ).fetchall()
                }

        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in {".git", ".venv", "venv", "node_modules", "__pycache__", "dist", "build", "scratch"}]
            for fname in filenames:
                fp = Path(dirpath) / fname
                ext = fp.suffix.lower()
                if ext not in {".py", ".js", ".ts", ".jsx", ".tsx"}:
                    continue
                if indexed + skipped_unchanged >= max_files:
                    break
                uri = str(fp.resolve())
                seen_uris.add(uri)
                raw = fp.read_text(encoding="utf-8-sig", errors="replace")
                import hashlib
                c_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
                if uri in prev_docs and prev_docs[uri][1] == c_hash:
                    skipped_unchanged += 1
                    continue
                old_doc_id = prev_docs[uri][0] if uri in prev_docs else None
                rel = fp.relative_to(root).as_posix()
                res = self.ingestion.ingest_text(
                    name=rel,
                    text=raw,
                    kb_id=kb_id,
                    owner_id=owner_id,
                    project_id=project_id,
                    fmt=ext.lstrip("."),
                    source_type="code",
                    source_uri=uri,
                    extract_graph=False,
                    supersedes_doc_id=old_doc_id,
                )
                doc_id = res["doc_id"]
                syms = self._extract_symbols(rel, ext, raw)
                with self.store._lock:
                    with self.store.connect() as conn:
                        if old_doc_id:
                            conn.execute("DELETE FROM kb_code_symbols WHERE doc_id=?", (old_doc_id,))
                        for s in syms:
                            conn.execute(
                                "INSERT INTO kb_code_symbols(symbol_id, doc_id, kb_id, project_id, owner_id, file_rel, language, symbol_kind, name, line_start, line_end, signature, updated_at) "
                                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                                (f"sym_{uuid.uuid4().hex[:12]}", doc_id, kb_id, project_id, owner_id, rel, s["language"], s["kind"], s["name"][:120], s["line_start"], s["line_end"], s["signature"][:200], now),
                            )
                        conn.commit()
                # Verified structural dependency edges for Python imports
                for s in syms:
                    if s["kind"] == "import":
                        self.graph.add_relation(
                            kb_id=kb_id,
                            owner_id=owner_id,
                            project_id=project_id,
                            src_name=rel,
                            rel_type="DEPENDE_DE",
                            dst_name=s["name"],
                            doc_id=doc_id,
                            evidence=f"{rel}:{s['line_start']} -> {s['signature']}",
                            confidence=0.98,
                            verification_status="verified",
                            src_type="file",
                        )
                symbols_count += len(syms)
                indexed += 1

        # Remove deleted files from index cleanly
        removed = 0
        for old_uri, (old_id, _) in prev_docs.items():
            if old_uri not in seen_uris:
                self.ingestion.delete_document(old_id, owner_id=owner_id)
                removed += 1

        return {"ok": True, "project_id": project_id, "indexed": indexed, "skipped_unchanged": skipped_unchanged, "removed": removed, "symbols_added": symbols_count}

    def _extract_symbols(self, rel: str, ext: str, source: str) -> List[Dict[str, Any]]:
        syms: List[Dict[str, Any]] = [{"language": ext.lstrip("."), "kind": "file", "name": rel, "line_start": 1, "line_end": max(1, len(source.splitlines())), "signature": rel}]
        if ext == ".py":
            try:
                tree = ast.parse(source, filename=rel)
            except SyntaxError:
                return syms
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    syms.append({"language": "py", "kind": "class", "name": node.name, "line_start": node.lineno, "line_end": getattr(node, "end_lineno", node.lineno), "signature": f"class {node.name}"})
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    kind = "test" if node.name.startswith("test_") else "function"
                    syms.append({"language": "py", "kind": kind, "name": node.name, "line_start": node.lineno, "line_end": getattr(node, "end_lineno", node.lineno), "signature": f"def {node.name}(...)"})
                    for dec in node.decorator_list:
                        dec_src = ast.unparse(dec) if hasattr(ast, "unparse") else ""
                        m = ROUTE_DECORATOR_RE.search(dec_src)
                        if m:
                            syms.append({"language": "py", "kind": "endpoint", "name": f"{m.group(1).upper()} {m.group(2)}", "line_start": node.lineno, "line_end": node.lineno, "signature": dec_src[:140]})
                elif isinstance(node, ast.Import):
                    for a in node.names:
                        syms.append({"language": "py", "kind": "import", "name": a.name, "line_start": node.lineno, "line_end": node.lineno, "signature": f"import {a.name}"})
                elif isinstance(node, ast.ImportFrom) and node.module:
                    syms.append({"language": "py", "kind": "import", "name": node.module, "line_start": node.lineno, "line_end": node.lineno, "signature": f"from {node.module} import ..."})
        else:
            for idx, line in enumerate(source.splitlines(), start=1):
                m = JS_SYMBOL_RE.search(line)
                if m:
                    syms.append({"language": ext.lstrip("."), "kind": "function", "name": m.group(1), "line_start": idx, "line_end": idx, "signature": line.strip()[:140]})
        return syms[:250]

    def query_symbols(self, *, project_id: str, owner_id: str = "owner", name_query: str = "") -> List[Dict[str, Any]]:
        q = f"%{name_query.strip()}%"
        with self.store._lock:
            with self.store.connect() as conn:
                rows = conn.execute(
                    "SELECT * FROM kb_code_symbols WHERE project_id=? AND owner_id=? AND name LIKE ? ORDER BY file_rel, line_start LIMIT 100",
                    (project_id, owner_id, q),
                ).fetchall()
        return [dict(r) for r in rows]


class ResearchEngine:
    """Structured multi-step internal research with source quality ranking and zero fake citations."""

    def __init__(self, graphrag: GraphRAGEngine, contradictions: ContradictionDetector, ingestion: KnowledgeIngestionEngine):
        self.graphrag = graphrag
        self.contradictions = contradictions
        self.ingestion = ingestion

    def investigate(
        self,
        question: str,
        *,
        user_id: str = "owner",
        kb_id: Optional[str] = None,
        project_id: Optional[str] = None,
        save_report: bool = False,
    ) -> Dict[str, Any]:
        # Decompose into focused sub-queries deterministically
        subqueries = [question.strip()]
        words = [w for w in normalize_text(question).split() if len(w) >= 4]
        if len(words) >= 4:
            subqueries.append(" ".join(words[:3]))
            subqueries.append(" ".join(words[-3:]))

        all_citations: Dict[str, Dict[str, Any]] = {}
        all_contradictions: Dict[str, Dict[str, Any]] = {}
        sufficient = False
        for sq in dict.fromkeys(subqueries):
            res = self.graphrag.retrieve(sq, user_id=user_id, kb_id=kb_id, project_id=project_id, top_k=5)
            sufficient = sufficient or bool(res["sufficient_evidence"])
            for c in res["citations"]:
                key = f"{c['doc_id']}::{c['chunk_id']}"
                q_weight = SOURCE_QUALITY_WEIGHTS.get(c["source_type"], SOURCE_QUALITY_WEIGHTS.get(c.get("fmt", ""), 0.6))
                if key not in all_citations or c["score"] > all_citations[key]["score"]:
                    all_citations[key] = {**c, "source_quality": q_weight}
            for cf in res["contradictions"]:
                all_contradictions[cf["conflict_id"]] = cf

        ranked_refs = sorted(all_citations.values(), key=lambda c: c["score"] * c["source_quality"], reverse=True)[:10] if sufficient else []
        conclusion = (
            f"Se encontraron {len(ranked_refs)} fragmento(s) verificable(s) y {len(all_contradictions)} contradicción(es) abierta(s)."
            if sufficient and ranked_refs
            else "Evidencia insuficiente en las fuentes autorizadas consultadas; no se inventan referencias."
        )
        saved_doc = None
        if save_report and ranked_refs:
            lines = [f"# Informe de investigación: {question}", "", f"**Conclusión:** {conclusion}", "", "## Evidencias verificadas"]
            for i, ref in enumerate(ranked_refs, start=1):
                loc = f"pág. {ref['page']}" if ref["page"] else ref["section"]
                lines.append(f"{i}. **{ref['doc_name']}** ({loc}, versión {ref['version']}): \"{ref['quote']}\"")
            saved_doc = self.ingestion.ingest_text(
                name=f"investigacion_{uuid.uuid4().hex[:6]}.md",
                text="\n".join(lines),
                kb_id=kb_id or "kb_default",
                owner_id=user_id,
                project_id=project_id or "",
                fmt="md",
                source_type="test_report",
            )
        return {
            "ok": True,
            "question": question,
            "subqueries": subqueries,
            "sufficient_evidence": sufficient and bool(ranked_refs),
            "conclusion": conclusion,
            "references": ranked_refs,
            "contradictions": list(all_contradictions.values()),
            "saved_document": saved_doc,
        }


class KnowledgeEvaluator:
    """Reproducible IR benchmark measuring Recall@K, Precision@K, MRR, ACL leakage & abstention."""

    def __init__(self, store: KnowledgeStore, search: HybridSearchEngine):
        self.store = store
        self.search = search

    def evaluate(
        self,
        cases: List[Dict[str, Any]],
        *,
        kb_id: str = "kb_default",
        user_id: str = "owner",
        k: int = 5,
    ) -> Dict[str, Any]:
        modes = ("bm25", "vector", "hybrid")
        summary: Dict[str, Any] = {}
        for mode in modes:
            recalls, precisions, mrrs, latencies = [], [], [], []
            abstention_ok = 0
            abstention_total = 0
            acl_leaks = 0
            for case in cases:
                expected_docs = set(case.get("expected_doc_ids") or [])
                forbidden_docs = set(case.get("forbidden_doc_ids") or [])
                expect_abstain = bool(case.get("expect_abstain", False))
                res = self.search.search(
                    case["query"],
                    user_id=case.get("user_id", user_id),
                    kb_id=kb_id,
                    mode=mode,
                    top_k=k,
                )
                hit_docs = [h["doc_id"] for h in res["hits"]]
                latencies.append(res["latency_ms"])
                acl_leaks += sum(1 for d in hit_docs if d in forbidden_docs)
                if expect_abstain:
                    abstention_total += 1
                    if not res["sufficient_evidence"]:
                        abstention_ok += 1
                    continue
                if expected_docs:
                    matched = len(expected_docs.intersection(hit_docs))
                    recalls.append(matched / len(expected_docs))
                    precisions.append(matched / max(1, len(hit_docs)))
                    rr = 0.0
                    for idx, did in enumerate(hit_docs, start=1):
                        if did in expected_docs:
                            rr = 1.0 / idx
                            break
                    mrrs.append(rr)
            summary[mode] = {
                "recall_at_k": round(sum(recalls) / max(1, len(recalls)), 4),
                "precision_at_k": round(sum(precisions) / max(1, len(precisions)), 4),
                "mrr": round(sum(mrrs) / max(1, len(mrrs)), 4),
                "abstention_accuracy": round(abstention_ok / max(1, abstention_total), 4) if abstention_total else None,
                "acl_leaks": acl_leaks,
                "avg_latency_ms": round(sum(latencies) / max(1, len(latencies)), 2),
            }
        eval_id = f"eval_{uuid.uuid4().hex[:10]}"
        with self.store._lock:
            with self.store.connect() as conn:
                conn.execute(
                    "INSERT INTO kb_eval_runs(eval_id, kb_id, metrics_json, created_at) VALUES (?, ?, ?, ?)",
                    (eval_id, kb_id, json.dumps(summary, ensure_ascii=False), utc_now_iso()),
                )
                conn.commit()
        return {"ok": True, "eval_id": eval_id, "k": k, "modes": summary}
