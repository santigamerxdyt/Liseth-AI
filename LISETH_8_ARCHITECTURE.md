# LISETH 8.0 — Arquitectura General (`app/intelligence/` + Firebase)

```mermaid
flowchart TB
    subgraph Core["Cerebro y Capacidades Existentes"]
        BR["BrainRouter"]
        KE["KnowledgeIntelligenceEngine (7.0)\nFTS5 + 1024d + GraphRAG"]
        AC["AutonomousCore (3.0)\nGoalManager + TaskScheduler"]
        IN["IntelligenceNetwork\nEd25519 + Sync E2E"]
    end

    subgraph Intel["LISETH 8.0 (app/intelligence/ — data/intelligence.sqlite3)"]
        PIE["PersonalIntelligenceEngine\nContexto selectivo"]
        ADE["AdvancedDecisionEngine\n10 pasos + matriz heurística"]
        POE["ProactiveOpportunityEngine\n8 estados + dedup"]
        SPE["StrategicPlanningEngine\nFases incrementales"]
        SAE["ScenarioAnalysisEngine\nEstimaciones vs hechos"]
        OLE["OutcomeLearningEngine\nEsperado vs real"]
    end

    subgraph FB["Firebase (liseth-saas-ai)"]
        Bridge["firebase_bridge.py\ngoogle-auth verify_firebase_token"]
        Rules["firestore.rules + storage.rules\n+ remoteconfig.template.json"]
        Func["functions/index.js (skeleton)\n+ Emulator Suite config"]
    end

    KE --> PIE
    AC --> PIE
    IN --> PIE
    PIE --> ADE --> SPE --> AC
    ADE --> OLE
    PIE --> POE
    PIE --> SAE
    Bridge --> Rules
    Bridge -.->|"pendiente ADC / Blaze"| Func
```

- **Aislamiento de datos:** `data/intelligence.sqlite3` (SQLite WAL), sin alterar `jarvis.db`, `knowledge.sqlite3`, `network.sqlite3`, `projects.sqlite3` ni `app/ops/*`.
- **Observabilidad:** trazas `opentelemetry-api` correlacionando `decision_id` y `decision_kind`.
