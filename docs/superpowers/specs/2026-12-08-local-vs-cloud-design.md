# Diseño: modelo local (Ollama) vs. nube, medido con el golden set

Fecha: 2026-12-08 · Rama: `feat/local-vs-cloud` · Estado: borrador para aprobar

## Intención

Comparar el LLM en la nube que ya usa docs-agent (`gpt-4.1-mini`) con modelos locales servidos por Ollama
(`llama3.2:3b` primero; `qwen2.5:7b` después, si el 3B funciona), con las mismas 30 preguntas del golden set y el
mismo juez. Es material de portafolio y de entrevista: una cifra honesta de cuánto se pierde (o no) al sacar la
generación de la nube, y en qué parte del agente se pierde. **No es para producción.**

## Objetivos

- Una variable `LLM_PROVIDER` (`cloud` por defecto, `ollama`) que cambia solo el modelo que **genera**: el
  clasificador (que también traduce) y el nodo de respuesta.
- Correr el golden set completo con cada modelo y guardar los resultados crudos en `eval/results/` con fecha.
- Un reporte `docs/local-vs-cloud.md` y una sección corta en el README.

## No objetivos

- Desplegar el modelo local o cambiar Render/Neon.
- Ajustar prompts, umbral o golden set para que el modelo local salga mejor.
- Medir modelos locales para embeddings.

## Anti-objetivos (fracaso aunque funcione)

- Que producción cambie en algo: sin `LLM_PROVIDER` en el entorno, el cliente, el modelo y las respuestas de error
  de `/ask` tienen que ser exactamente los de hoy.
- Que un fallo del modelo local se esconda: JSON mal formado o timeout cuentan como fallo y quedan con su tipo.
- Que el juez cambie entre corridas: siempre la nube, el mismo `JUDGE_MODEL`.
- Exagerar: si el local sale peor, se dice tal cual.

## Restricciones

- Nunca leer, imprimir ni editar `.env`. `DATABASE_URL` se pasa en la línea de comando, apuntando a la base local.
- Docker: solo se levanta el servicio `db` de `docker-compose.yml` de docs-agent (permiso dado). MedicionHoras y
  cualquier otro contenedor no se tocan. Al final, se apaga o se pregunta.
- Antes de correr: verificar que la base local tenga el corpus (chunks y fuentes) y compararlo con lo esperado
  (producción: 1 128 fragmentos, 1 070 secciones, docs FastAPI 0.162.0). Si está vacía o distinta: parar y proponer.
- Sin commit hasta que el dueño lo pida. Firma: `Co-Authored-By: Anderson Palomino <andersonpalominosandoval@gmail.com>`.
- Hardware: Ryzen 7 8845HS, 13,8 GB de RAM, Radeon 780M integrada (2 GB). Lo probable es que Ollama corra en CPU.

## Enfoques

**Qué se compara (decidido por el dueño: A).**
- **A. De punta a punta (elegido):** el modelo local clasifica, traduce y responde; la búsqueda (embeddings de
  OpenAI + pgvector) es la misma, pero para las 15 preguntas en español recibe la traducción del modelo local. Es lo
  que pasaría de verdad con un agente local. Cada caso guarda `search_query`, `translated` y `best_distance` (ya
  existen en las filas de la evaluación), así que un fallo se atribuye a la traducción (distancia sobre el umbral o
  página equivocada) o a la respuesta.
- B. Fijar la traducción de la nube y que el local solo responda: aísla mejor la generación, pero no mide un agente
  local y complica el código. Descartado.

**Cómo se conecta Ollama (decisión mía).**
- **Interfaz compatible con OpenAI de Ollama (elegido):** otro cliente `OpenAI(base_url=<OLLAMA_BASE_URL>/v1,
  api_key="ollama")`. Los nodos siguen usando `client.chat.completions.parse(response_format=<modelo Pydantic>)`
  sin cambios. La doc de Ollama lista `response_format` como soportado, pero no confirma explícitamente
  `json_schema` con `.parse`: se verifica con una sola pregunta antes de la corrida completa. Si no funciona, se para
  y se avisa (no se cambia de enfoque sin hablarlo).
- Cliente nativo `ollama` o `ChatOllama` de LangChain: dependencia nueva y reescribir los dos nodos. Descartado.

## Diseño

### 1. Configuración (`src/docs_agent/config.py`)
- `llm_provider: Literal["cloud", "ollama"] = "cloud"`; un valor distinto falla al arrancar.
- `ollama_model: str = "qwen2.5:7b"`, `ollama_base_url: str = "http://localhost:11434"`.
- `ollama_timeout_s: float = 300` (por llamada HTTP al modelo local; ver timeouts).
- `OLLAMA_MODEL` se pasa en la línea de comando en cada corrida (`llama3.2:3b` primero); el valor por defecto
  `qwen2.5:7b` es el que pediste y no se cambia.
- Propiedad `generation_model`: `chat_model` con `cloud`, `ollama_model` con `ollama`.

### 2. Selector de cliente (`src/docs_agent/llm.py`, nuevo)
- `make_chat_client(settings, wrapper=None)`: con `cloud` devuelve **lo mismo que `make_openai` hoy** (misma key,
  `timeout=30`, `max_retries=2`; `make_openai` delega o se reusa sin cambiar su comportamiento); con `ollama`,
  `OpenAI(base_url=f"{ollama_base_url.rstrip('/')}/v1", api_key="ollama", timeout=ollama_timeout_s, max_retries=0)`.
  El `wrapper` de LangSmith se aplica igual en ambos.
- `api.get_openai` usa el selector: con el valor por defecto el cliente es idéntico al actual (test que lo fija).
- `agent/graph.py`: los dos nodos usan `settings.generation_model` en lugar de `settings.chat_model`.
- El servidor MCP (embeddings) no se toca: es otro proceso con su propio cliente de OpenAI.

### 3. Formato estructurado inválido
- Nueva excepción `StructuredOutputError(node, cause)` en `llm.py`. `classify_question` y `answer_question` envuelven
  `pydantic.ValidationError`, `openai.LengthFinishReasonError` y `openai.ContentFilterFinishReasonError` de `.parse`
  y la levantan con el nodo (`classify` | `answer`) y el tipo original; se registra con `logger.warning`.
- El rechazo del modelo (`parsed is None`) se sigue tratando como hoy.
- `/ask` no la atrapa: hoy un `ValidationError` ya sale como 500 y así sigue (producción igual).
- `scripts/evaluate.py` la atrapa: `row["error"] = "StructuredOutputError"`, `row["error_detail"] = "<nodo>:<TipoOriginal>"`.

### 4. Timeouts (decisión mía tras la revisión)
- Por pregunta: `--question-timeout` en `evaluate.py` (por defecto **300 s**, `0` = sin tope) envuelve el `ainvoke`
  con `asyncio.wait_for`; si vence, `row["error"] = "QuestionTimeout"`. La latencia registrada es la real hasta el
  corte. 300 s y no menos: el prompt de respuesta llega a ~2,2k tokens y en CPU un tope corto mediría el hardware,
  no la calidad. Si en la pregunta de prueba la latencia se acerca al tope, se avisa antes de la corrida completa.
- Por llamada: `ollama_timeout_s` (300 s) en el cliente, sin reintentos; un vencimiento queda como
  `APITimeoutError` (ya atrapado como `openai.OpenAIError`).
- `asyncio.wait_for` no mata el hilo que espera a Ollama, y Ollama atiende de a una petición: tras un
  `QuestionTimeout`, la evaluación **espera a que ese hilo termine, fuera del cronómetro**, antes del caso siguiente,
  para que su latencia no salga inflada ni se corte en cadena.
- **Calentamiento:** con `ollama`, una llamada corta al modelo antes del primer caso, fuera del cronómetro, para que
  la carga del modelo en memoria no caiga en la latencia de g01.

### 4b. Contexto de Ollama (decisión mía tras la revisión)
- Ollama recorta en silencio un prompt más largo que su contexto (por defecto 2048 o 4096 según la versión), y por la
  interfaz compatible no se puede fijar por petición. El prompt más grande registrado es ~2,2k tokens.
- Se fija `OLLAMA_CONTEXT_LENGTH=8192` al arrancar Ollama (va en los comandos del paso 2 y en el reporte). No es
  ajustar a favor del local: es que el modelo reciba el mismo prompt completo que recibe la nube.
- Detección igual: cada caso guarda los `prompt_tokens` de ambos nodos; si alguno llega a 8 192 − 32, el caso se
  marca `context_truncated` y cuenta como fallo con ese tipo. En la pregunta de prueba se comprueba que
  `prompt_tokens` coincide con el orden de magnitud de la nube.

### 5. Evaluación (`scripts/evaluate.py`)
- Dos clientes: `gen_client = make_chat_client(settings, wrapper)` para el grafo y `judge_client = make_openai(wrapper)`
  para el juez. `run_cases` recibe `judge_client` aparte.
- Costo del grafo: con `ollama`, el chat se cobra a 0 (copia de `Settings` con tarifas de chat en 0); los
  embeddings siguen con su tarifa. El juez se cobra siempre con las tarifas de la nube.
- `--label` para el nombre del archivo: `2026-12-XX-cloud.json`, `-llama3.2-3b`, `-qwen2.5-7b` (`results_path` ya
  soporta label y nunca pisa).
- `run` agrega `llm_provider`, `generation_model`, `question_timeout_s` y `platform` (SO y procesador).

### 6. Comparación (`src/docs_agent/evaluation/provider_compare.py` + `scripts/compare_providers.py`, nuevos)
Lee los JSON de las tres corridas y produce la tabla en Markdown. **Sobre 30, los errores cuentan como fallo** (hoy
`compute_metrics` excluye los casos con error; aquí no se excluyen). Por modelo:
- **Rutas correctas /30** y por idioma (**es /15, en /15**).
- **Falsos "no sé"**: `expected_route == "answer"` y respondió `no_se`.
- **Respuestas inventadas** (definición del dueño, con el desglose visible): respondió (`route == "answer"`) y además
  alguna de: debía decir "no sé" (`expected_route == "no_se"`); sin cita válida (`grounded` falso); el juez marcó al
  menos una afirmación no apoyada; no citó ninguna de las `expected_urls`. Se muestra cuántas caen en cada causa,
  porque "cita distinta a la esperada" puede ser una página válida (caso g01) y no debe confundirse con inventar.
- **Errores** por tipo (`StructuredOutputError` por nodo, `QuestionTimeout`, `APITimeoutError`, otros).
- **Atribución en español** (decisión mía tras la revisión). *Fallo* = ruta incorrecta, respuesta inventada o
  error. Cada fallo en español cae en una sola categoría, en este orden:
  1. **error**: `StructuredOutputError`, timeout o recorte de contexto (con el nodo y el tipo);
  2. **clasificador**: la decisión de dominio fue la equivocada (cortó una válida como fuera de dominio, o dejó
     pasar una que debía ser "no sé"). Aquí caen los casos con `expected_urls` vacío;
  3. **traducción/búsqueda**: pasó el clasificador, `expected_urls` no vacío, y la distancia quedó sobre el umbral o
     ninguna `expected_url` está entre las recuperadas;
  4. **respuesta**: la búsqueda trajo la página esperada bajo el umbral y aun así la respuesta salió inventada.
  El mismo desglose se calcula para la nube, para comparar dónde pierde cada uno.
- **Latencia p50 y p95** por pregunta (incluye errores, con su tiempo real).
- **Costo por 1 000 preguntas**: media de `cost_usd` del grafo (sin juez) × 1 000. Local: solo embeddings; el texto
  menciona el hardware.

### 7. Reporte
- `docs/local-vs-cloud.md`: tabla, hardware y versión de Ollama, 3 ejemplos concretos (aciertos o fallos del local,
  con la traducción y la distancia), conclusión honesta: cuándo conviene local (datos sensibles, costo, sin
  internet) y cuándo no.
- README: sección corta "Modelo local vs. nube" con la tabla y link al reporte.
- `docs/decisiones.md`: D42 con la decisión (A, interfaz compatible, definición de "inventada", timeouts). Decisión
  mía, siguiendo la convención del repo de anotar cada decisión.

### 8. Tests (sin Ollama real, con fakes)
- Selector: por defecto `cloud` con la misma configuración del cliente actual; `ollama` con `base_url` `/v1`,
  `api_key="ollama"`, `max_retries=0` y su timeout; `generation_model`; valor inválido rechazado.
- `classify_question` y `answer_question`: un fake que levanta `ValidationError` / `LengthFinishReasonError` →
  `StructuredOutputError` con el nodo correcto.
- `run_cases`: JSON inválido y timeout quedan como error con su tipo y la corrida sigue; el juez usa `judge_client`,
  nunca el de generación; costo de chat 0 con `ollama`.
- `provider_compare`: métricas sobre 30 con errores contados, por idioma, desglose de inventadas.
- La suite completa sigue pasando (los tests de base usan la base de test local).

## Orden de trabajo
1. Paso 1 (código y tests). 2. Comandos de instalación de Ollama y `llama3.2:3b` (lo hace el dueño; se espera su
confirmación). 3. Levantar solo `db`, verificar el corpus, una pregunta de prueba con el 3B, corrida nube y corrida
3B. 4. Si el 3B funciona, `qwen2.5:7b` (con visto bueno). 5. Reporte, README, D42. 6. Apagar `db` o preguntar.

## Lo que queda al implementador
Nombres internos, forma exacta de la tabla Markdown y cómo se ordenan los ejemplos, siempre dentro de lo de arriba.
