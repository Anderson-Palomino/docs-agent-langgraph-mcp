# Evaluación del 2026-12-08

Modelo `llama3.2:3b` (ollama) · juez `gpt-4.1-mini` · umbral 0.52 · k=5 · docs FastAPI 0.162.0 · golden `eval/golden_set.json`
Solo los casos: g02, g10, g22

## Métricas

| Métrica | Valor |
|---|---|
| Casos | 3 casos (2 sin error · 1 error) |
| Exactitud de ruta | 100.0% (2/2) |
| Matriz de ruta | answer ok 1 · no_se ok 1 · falsos "no sé" 0 · falsos "respondí" 0 |
| Acierto de fuente (al menos una) | 100.0% (1/1) |
| Acierto de fuente in_multi (todas) | — (0/0) |
| Citas válidas (grounded) | 100.0% (1/1) |
| Fidelidad (media del juez) | 1.00 (1 juzgada / 1 respondida) |
| Respuestas con alguna afirmación no apoyada | 0.0% (0/1) |
| Latencia del grafo p50 | 17,937 ms |
| Latencia del grafo p95 | 28,141 ms |
| Costo (casos sin error) | 0.0008 USD |
| Costo por pregunta (casos sin error) | 0.0004 USD |
| Costo del juez (casos sin error) | 0.0008 USD |
| Costo total de la corrida (todos los casos) | 0.0008 USD |
| Tokens de la corrida (todos los casos) | 4,160 |

## Umbrales (simulación offline sobre `best_distance`)

| Umbral | Cortados por clasificador | Cortados por umbral | Falsos "no sé" (clasificador) | Falsos "no sé" (umbral) | Falsos "respondí" | Exactitud de ruta |
|---|---|---|---|---|---|---|
| 0.48 | 1 | 1 | 0 | 1 | 0 | 50.0% (1/2) |
| 0.50 | 1 | 0 | 0 | 0 | 0 | 100.0% (2/2) |
| 0.52 (actual) | 1 | 0 | 0 | 0 | 0 | 100.0% (2/2) |
| 0.55 | 1 | 0 | 0 | 0 | 0 | 100.0% (2/2) |
