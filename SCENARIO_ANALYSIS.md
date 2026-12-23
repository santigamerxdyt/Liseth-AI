# Análisis de Escenarios (`ScenarioAnalysisEngine`)

Compara cuatro escenarios por defecto (`current`, `optimized`, `conservative`, `alternative`) para decisiones técnicas, operativas, financieras o de arquitectura:
- Separa `verified_facts` de `scenarios` (siempre marcados con `is_estimate: true`).
- Incluye un descargo explícito: *"Comparación analítica basada en estimaciones y supuestos explícitos; no sustituye revisión humana ni constituye un resultado real garantizado."*
- `requires_human_review` permanece activo para evitar decisiones financieras, legales o contractuales autónomas.
