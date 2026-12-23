"""
LISETH 7.0 — Knowledge Intelligence Engine.
Provides unified document ingestion, incremental SQLite FTS5 + vector indexing,
hybrid RRF search, evidence-backed Knowledge Graph & GraphRAG, provenance tracking,
temporal memory lifecycle, project code intelligence, structured research, and
reproducible evaluation metrics.
"""
from app.knowledge.embeddings import EmbeddingProvider, LocalHashSemanticEmbedder
from app.knowledge.engine import KnowledgeIntelligenceEngine, knowledge_engine
from app.knowledge.ingestion import KnowledgeIngestionEngine
from app.knowledge.lifecycle import (
    KnowledgeEvaluator,
    MemoryLifecycleManager,
    ProjectKnowledgeEngine,
    ResearchEngine,
)
from app.knowledge.search import (
    ENTITY_TYPES,
    RELATION_TYPES,
    GraphRAGEngine,
    HybridSearchEngine,
    KnowledgeGraphEngine,
)
from app.knowledge.store import KnowledgeStore

__all__ = [
    "ENTITY_TYPES",
    "EmbeddingProvider",
    "GraphRAGEngine",
    "HybridSearchEngine",
    "KnowledgeEvaluator",
    "KnowledgeGraphEngine",
    "KnowledgeIngestionEngine",
    "KnowledgeIntelligenceEngine",
    "KnowledgeStore",
    "LocalHashSemanticEmbedder",
    "MemoryLifecycleManager",
    "ProjectKnowledgeEngine",
    "RELATION_TYPES",
    "ResearchEngine",
    "knowledge_engine",
]
