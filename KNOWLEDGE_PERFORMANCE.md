# Rendimiento y Almacenamiento — LISETH 7.0 (`KNOWLEDGE_PERFORMANCE.md`)

**Fecha:** 2026-12-22 · **Benchmark reproducible:** `bench_knowledge.py` (50 documentos Markdown con FTS5 + vectores `float32` + extracción de grafo) sobre SQLite `3.50.4` en Windows 11.

## Comparativa Antes vs Después (`256d` → `1024d`)

| Métrica | `local-hash-ngram-v1` (256d) | `local-hash-ngram-v2-1024` (1024d) | Impacto |
| --- | --- | --- | --- |
| Tiempo total ingestión (50 docs) | `3038.35 ms` (`60.77 ms/doc`) | `3122.18 ms` (`62.44 ms/doc`) | `+2.7%` |
| Tamaño SQLite (50 docs) | `344.0 KiB` | `504.0 KiB` | `+160 KiB` (4 KiB/chunk) |
| Delta RAM RSS | `+0.98 MiB` | `+1.25 MiB` | Marginal |
| Ruido coseno consulta ajena (*"paella valenciana..."*) | `0.1438` | `0.0231` | **6.2× menos ruido** |
| Abstención (`vector` / `hybrid`) | `0.0` (falso positivo) | **`1.0`** | Corregido |

## Ablación de Búsqueda (`k=5`, 7 casos con IDs exactos, morfología y abstención)

| Modo | `Recall@5` | `Precision@5` | `MRR` | Abstención | Fugas ACL | Latencia media |
| --- | --- | --- | --- | --- | --- | --- |
| `bm25` (SQLite FTS5) | `0.8333` | `0.8333` | `0.8333` | `1.0` | `0` | `4.73 ms` |
| `vector` (`1024d` coseno) | `0.7667` | `0.5000` | `1.0` | `1.0` | `0` | `4.83 ms` |
| `hybrid` (`RRF k=60` + exact) | `0.8000` | `0.5333` | **`1.0`** | **`1.0`** | **`0`** | `5.35 ms` |

- **GraphRAG (2 saltos, 40 aristas):** `28.65 ms`.
- **Coste de embeddings:** **`\$0.00`** (100 % local en `numpy`).
- **Decisión de infraestructura:** no se incorpora Neo4j, Qdrant, Chroma ni PyTorch; SQLite WAL + FTS5 + `numpy` cubre holgadamente el volumen de un asistente personal/equipo pequeño con `< 2 MiB` de sobrecarga RSS.
