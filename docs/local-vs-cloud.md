# Modelo local (Ollama) vs. nube

Comparación del modelo que **genera** en docs-agent (el clasificador, que también traduce, y el nodo de respuesta)
entre la nube (`gpt-4.1-mini`) y dos modelos locales servidos por Ollama, con el golden set de 30 preguntas y el
mismo juez en la nube. Es una medición para portafolio, no un cambio de producción: sin `LLM_PROVIDER`, la demo sigue
usando la nube (D42).

## Cómo se midió

- **Qué cambia:** solo el modelo que genera, con `LLM_PROVIDER=ollama` y `OLLAMA_MODEL`. Los embeddings
  (`text-embedding-3-small`), la búsqueda en pgvector, el umbral (0.52), los prompts y el golden set son los mismos.
- **De punta a punta:** el modelo local también traduce las preguntas en español; la búsqueda recibe su traducción.
  Cada caso guarda la traducción y la distancia, para saber si un fallo vino de la búsqueda o de la respuesta.
- **Juez:** siempre `gpt-4.1-mini` en la nube, con el mismo prompt (D38), para los tres.
- **Errores:** un JSON mal formado, un corte por tiempo o un prompt recortado cuentan como fallo sobre 30.
- **Tope por pregunta:** 300 s, sin límite de tokens de salida (igual que en la nube).
- **Una sola corrida por modelo**, el 2026-12-08, con la misma base local (1 128 fragmentos, docs FastAPI 0.162.0).
- **Hardware local:** AMD Ryzen 7 8845HS, 13,8 GB de RAM. La GPU integrada (Radeon 780M, gfx1103) no está soportada
  por ROCm en Ollama, así que todo corrió **100% en CPU**. Ollama 0.40.21, contexto fijado en 8 192 tokens
  (`OLLAMA_CONTEXT_LENGTH`); ningún prompt se recortó (el log de Ollama marca `truncated = 0`).
- **Formato estructurado:** se verificó que Ollama recibe y **aplica** el esquema JSON de `.parse`: ante un prompt que
  pide otras claves, devuelve igual las del esquema; en modo JSON simple, sin esquema, devuelve las que pide el prompt.

Resultados crudos: `eval/results/2026-12-08-cloud.json`, `-llama3.2-3b.json`, `-qwen2.5-7b.json` (y la prueba de
humo de 3 preguntas, `-smoke-llama3.2-3b.json`). Tabla generada con `scripts/compare_providers.py`.

## Resultados

| Métrica | gpt-4.1-mini (nube) | llama3.2:3b (local) | qwen2.5:7b (local) |
|---|---|---|---|
| Rutas correctas | 26/30 | 24/30 | 28/30 |
| Rutas correctas en español | 12/15 | 12/15 | 14/15 |
| Rutas correctas en inglés | 14/15 | 12/15 | 14/15 |
| Falsos "no sé" | 1 | 2 | 1 |
| Respuestas inventadas | 7 | 16 | 8 |
| · debía decir "no sé" | 2 | 2 | 1 |
| · sin cita válida | 3 | 9 | 1 |
| · afirmación no apoyada (juez) | 2 | 11 | 6 |
| · citó otra página que la esperada | 3 | 9 | 2 |
| Errores | 0 | 1 corte por tiempo | 0 |
| Fallos en español: error / clasificador / búsqueda / respuesta | 0 / 1 / 1 / 3 | 0 / 0 / 3 / 6 | 0 / 0 / 1 / 3 |
| Latencia p50 / p95 por pregunta | 4,8 s / 8,8 s | 20,5 s / 39,1 s | 35,1 s / 71,7 s |
| Costo API por 1 000 preguntas (sin juez) | US$0,90 | ≈US$0,0003 (solo embeddings) | ≈US$0,0003 (solo embeddings) |

"Respuestas inventadas" cuenta un caso respondido que cumple **al menos una** de las causas de abajo (un caso puede
tener varias). "Citó otra página que la esperada" no siempre es inventar: a veces la página citada también es válida.
El costo local no incluye el equipo ni la electricidad; el juez costó entre US$0,017 y US$0,023 por corrida.

## Tres ejemplos

**1. g07, el 3B no traduce y pierde una pregunta básica.**
"¿Cómo creo un middleware que mida el tiempo de cada petición y lo agregue en una cabecera?"
La nube y qwen buscaron con una traducción completa en inglés y quedaron a 0,477 y 0,471: respondieron citando
`tutorial/middleware`. El 3B buscó con "Agregar cabecera con tiempo de petición en FastAPI middleware" (en español,
como 13 de sus 15 consultas en español) y quedó a 0,557, sobre el umbral: falso "no sé". Es el patrón del 3B: sus
fallos en español vienen de la búsqueda (3) y de la respuesta (6), no del clasificador.

**2. g10, el 3B se queda generando.**
"How do I declare a request body using a Pydantic model?", la pregunta más básica del golden set. La búsqueda fue
perfecta (0,320, la misma para los tres), pero el nodo de respuesta del 3B generó unos 3 200 tokens sin cerrar el
JSON (una respuesta normal tiene ~100) y llegó al tope de 300 s. Pasó igual en la prueba de humo y en la corrida
completa. El esquema JSON se estaba aplicando: limita la forma, no el largo del texto. qwen respondió en 41 s, pero
citó 4 páginas y el juez marcó 2 afirmaciones no apoyadas.

**3. g09, qwen acierta donde la nube falla, pero agrega de su cosecha.**
"¿Cómo limito la longitud máxima de un parámetro de consulta de texto?" La nube tradujo "...of type string?" y quedó a
0,579 (falso "no sé", el mismo de las corridas anteriores, D41). qwen tradujo "...a query parameter in FastAPI?",
quedó a 0,452 y respondió citando `query-params-str-validations`. Pero el juez marcó como no apoyado su ejemplo de
"máximo de 50 caracteres": el valor no está en el contexto. Es el patrón de qwen: responde más (rutas 28/30), pero con
más afirmaciones no apoyadas que la nube (6 respuestas contra 2).

Un cuarto caso vale para la entrevista: **g25** (rutas de Starlette puro, que debe dar "no sé"). Hoy el clasificador
de la nube la dejó pasar y respondió; el 2026-11-25, con el mismo prompt y `temperature=0`, la había cortado. Los dos
locales la cortaron. La nube tampoco es determinista.

## Conclusión

- **qwen2.5:7b iguala o supera a la nube en rutas (28/30 contra 26/30), pero no en fidelidad.** Responde más preguntas
  válidas en español porque traduce bien, pero 6 de sus respuestas tienen afirmaciones que el contexto no apoya
  (2 en la nube). Con 30 casos y una corrida, 2 casos de diferencia en rutas están dentro del ruido: la nube misma
  cambió un caso (g25) entre dos corridas. No se puede decir que qwen sea mejor; sí que no es claramente peor en rutas
  y que inventa algo más.
- **llama3.2:3b es claramente peor.** Casi no traduce, por eso sus búsquedas en español quedan más lejos del corpus;
  inventa más del doble (16 contra 7) y se colgó en la pregunta más básica.
- **La latencia es el costo real del modelo local en este equipo:** 7 veces más lento en la mediana con qwen
  (35 s contra 5 s) y 8 veces en la p95. Para una demo pública en CPU no sirve.

**Cuándo conviene un modelo local:**
- Datos sensibles que no pueden salir de la máquina o de la red de la empresa (las preguntas y los fragmentos de la doc
  nunca salen; aquí los embeddings sí siguen en la nube, así que este agente no es 100% local).
- Mucho volumen y poca prisa (procesamiento por lotes): el costo de API de generación es cero.
- Sin internet, o con requisitos de residencia de datos.

**Cuándo no:**
- Cuando importa la latencia (una demo o un chat en vivo) y solo hay CPU.
- Cuando la fidelidad importa más que la cobertura: el 7B respondió más pero con más afirmaciones no apoyadas.
- Con modelos chicos (3B): el ahorro no compensa los fallos de traducción y respuesta.
- A este volumen el ahorro es irrelevante: la nube cuesta US$0,90 por cada 1 000 preguntas.

## Limitaciones

- 30 casos y una corrida por modelo: cifras orientativas, no estadísticas. El golden set se usó para ajustar el prompt
  de traducción con la nube (D40), lo que podría favorecer a la nube.
- El juez es `gpt-4.1-mini`, el mismo modelo que la columna de la nube: podría ser más indulgente con su propio estilo.
- Latencias medidas en un portátil sin GPU usable; con una GPU soportada serían otras.
- Los embeddings siguen en OpenAI: un agente 100% local necesitaría además embeddings locales y re-ingerir el corpus.
