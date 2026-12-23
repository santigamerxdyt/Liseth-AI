# LISETH 7.0 — Arquitectura del Ecosistema de Conocimiento (`app/knowledge/`)

```mermaid
flowchart TB
    subgraph Sources["Fuentes Autorizadas"]
        Files["PDF / DOCX / XLSX / PPTX\nHTML / JSON / YAML / CSV / MD / OCR"]
        Code["Repositorios Python / JS / TS"]
        Mem["Memorias y Decisiones\n(7 niveles temporales)"]
    end

    subgraph Pipeline["KnowledgeIngestionEngine (ingestion.py)"]
        Sec["Redacción de secretos +\nsanitización prompt-injection"]
        Chunk["Segmentación con página/sección\n+ dedup SHA-256"]
    end

    subgraph Store["SQLite WAL + FTS5 (data/knowledge.sqlite3)"]
        FTS["kb_chunks_fts\n(BM25 unicode61)"]
        Vec["kb_embeddings\n(float32 numpy L2-norm)"]
        KG["kb_entities + kb_relations\n(evidencia obligatoria)"]
        Sym["kb_code_symbols\n(AST + imports)"]
        Conf["kb_contradictions +\nkb_memories"]
    end

    subgraph Query["Recuperación y Respuestas"]
        Hyb["HybridSearchEngine\n(BM25 + Vector + Exact RRF k=60)"]
        GRAG["GraphRAGEngine\n(BFS max_hops=2 + citas)"]
        Res["ResearchEngine +\nKnowledgeEvaluator"]
        BR["BrainRouter\n(<UNTRUSTED_KNOWLEDGE_EVIDENCE>)"]
    end

    Sources --> Sec --> Chunk
    Chunk --> FTS
    Chunk --> Vec
    Chunk --> KG
    Code --> Sym
    FTS --> Hyb
    Vec --> Hyb
    Hyb --> GRAG
    KG --> GRAG
    Conf --> GRAG
    GRAG --> Res
    GRAG --> BR
```

## Principios de Diseño

1. **Sin infraestructura pesada externa:** reutiliza SQLite `3.50.4` con **FTS5 nativo**, `numpy 2.4.4`, `pypdf`, `python-docx`, `openpyxl`, `python-pptx`, `beautifulsoup4`, `pyyaml` y `document_tools.extract_local` (OCR Windows). No requiere Neo4j, Qdrant, Chroma ni PyTorch.
2. **Aislamiento de almacenamiento:** persiste en `data/knowledge.sqlite3`, manteniendo intactos `data/jarvis.db`, `data/projects.sqlite3`, `data/network.sqlite3` y `app/ops/*`.
3. **Integración con el cerebro existente:** `app/services/brain_router.py` invoca `knowledge_engine.build_grounded_context(...)` únicamente cuando la consulta requiere contexto interno, cercando los fragmentos en `<UNTRUSTED_KNOWLEDGE_EVIDENCE>`.
4. **Seguridad backend obligatoria:** el filtrado ACL (`owner_id`, `workspace_id`, `project_id`, `is_shared`, `allowed_users`) se aplica antes del ranking BM25, vectorial, exacto y de la expansión BFS del grafo.
