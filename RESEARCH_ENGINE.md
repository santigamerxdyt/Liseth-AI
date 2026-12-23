# Motor de Investigación — LISETH 7.0 (`ResearchEngine`)

## Flujo Estructurado

1. Descompone la pregunta en subconsultas focalizadas (consulta completa, primeros 3 términos clave y últimos 3 términos clave cuando aplica).
2. Ejecuta `GraphRAGEngine.retrieve()` sobre cada subconsulta respetando filtros ACL.
3. Pondera las referencias recuperadas según `SOURCE_QUALITY_WEIGHTS` (`official_docs=1.0`, `code=0.95`, `test_report=0.92`, `pdf=0.85`, `docx=0.82`, `md=0.8`, `file=0.78`, `manual=0.65`, `unverified=0.35`).
4. Recopila contradicciones abiertas (`kb_contradictions`) vinculadas a los documentos citados.
5. **Abstención honesta:** si ninguna subconsulta alcanza evidencia suficiente (`sufficient_evidence=False`), devuelve `references: []` y una conclusión explícita indicando falta de evidencia.
6. Cuando `save_report=True` y existen evidencias verificadas, guarda el informe Markdown resultante en la base de conocimiento con procedencia y citas literales.

## Limitación Actual

El motor consulta las fuentes internas indexadas autorizadas. La investigación web externa en vivo depende de conectores/APIs de búsqueda configurados fuera de este módulo y no se simula aquí.
