# Personal Intelligence Engine (`app/intelligence/engine.py`)

Coordina el contexto selectivo antes de cada decisión importante sin volcar toda la memoria:
- Evidencia verificada de `KnowledgeIntelligenceEngine.graphrag.retrieve()` (limitada por `owner_id` y `project_id`).
- Hasta 5 objetivos resumidos de `AutonomousCore.goals`.
- Estado real de nodos en línea de `IntelligenceNetwork.get_monitor()`.
- Etiquetado explícito separando `confirmed_facts`, `inferences` y `assumptions`.
- Detección de oportunidades reales (`scan_opportunities_from_system`): contradicciones abiertas de conocimiento y configuración pendiente de credenciales servidor Firebase.
