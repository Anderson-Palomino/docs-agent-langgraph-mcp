# Modelo local (Ollama) vs. nube: plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Elegir con `LLM_PROVIDER` el modelo que genera (clasificador + respuesta), correr el golden set con la nube y con Ollama, y compararlos con el mismo juez.

**Architecture:** Ollama se usa por su interfaz compatible con OpenAI: otro cliente `OpenAI(base_url=.../v1)` que entra al grafo por el mismo `deps.openai`. El juez recibe siempre el cliente de la nube. La comparación es un módulo nuevo que lee los JSON de `eval/results/`.

**Tech Stack:** Python 3.12, openai 1.109.1, pydantic-settings, LangGraph, pytest, Postgres+pgvector (Docker), Ollama.

**Spec:** `docs/superpowers/specs/2026-12-08-local-vs-cloud-design.md`

## Global Constraints

- Sin `LLM_PROVIDER` en el entorno, `/ask` usa el mismo cliente (`make_openai`, `timeout=30`, `max_retries=2`), el mismo modelo (`gpt-4.1-mini`) y los mismos códigos de error que hoy.
- `LLM_PROVIDER` ∈ {`cloud`, `ollama`}, por defecto `cloud`; `OLLAMA_MODEL="qwen2.5:7b"`; `OLLAMA_BASE_URL="http://localhost:11434"`; `OLLAMA_TIMEOUT_S=300`; `OLLAMA_CONTEXT_LENGTH=8192`.
- El juez es siempre `JUDGE_MODEL` (`gpt-4.1-mini`) con el cliente de la nube.
- Embeddings y búsqueda sin cambios (el servidor MCP no se toca).
- Nunca leer, imprimir ni editar `.env`. Docker: solo `docker start docs-agent-langgraph-mcp-db-1` (y `docker stop` del mismo al final, previa pregunta). Sin commits hasta que el dueño lo pida.
- Tests sin Ollama ni OpenAI reales (fakes).

## Review Focus

1. Un `ValidationError` en la nube por `/ask` debe seguir siendo 500 y un `LengthFinishReasonError` 502 (como hoy): `StructuredOutputError` envuelve solo `pydantic.ValidationError` y no hereda de `openai.OpenAIError` → test en Task 2.
2. Pregunta que vence el tope mientras Ollama sigue procesando: la siguiente no debe heredar la demora → test en Task 3 (`test_question_timeout_waits_for_orphan_outside_timer`).
3. Tests existentes de `main` hacen `monkeypatch` de `api.make_openai`: el selector debe resolver `make_openai` en tiempo de llamada → test en Task 1 (`test_make_chat_client_cloud_uses_make_openai`).
4. Caso con error y sin `route`: la comparación debe contarlo como fallo sobre 30 (hoy `compute_metrics` lo excluye) → test en Task 4.
5. Pregunta fuera de dominio en español con fallo de clasificador y `expected_urls` vacío: categoría "clasificador", nunca "traducción" → test en Task 4.

---

### Task 1: Proveedor configurable

**Files:**
- Modify: `src/docs_agent/config.py`, `src/docs_agent/api.py:93-100`, `src/docs_agent/agent/graph.py:115,171`
- Create: `src/docs_agent/llm.py`
- Test: `tests/test_llm_provider.py`

**Interfaces:**
- Produces: `Settings.llm_provider: Literal["cloud","ollama"]`, `ollama_model`, `ollama_base_url`, `ollama_timeout_s: float`, `ollama_context_length: int`, propiedad `Settings.generation_model -> str`; `llm.make_ollama_client(settings, wrapper=None) -> OpenAI`; `llm.warm_up(client, model) -> None`; `api.make_chat_client(settings, wrapper=None) -> OpenAI`.

- [ ] **Step 1: tests que fallan** en `tests/test_llm_provider.py`:
  - `test_default_provider_is_cloud`: `Settings(_env_file=None).llm_provider == "cloud"` y `generation_model == "gpt-4.1-mini"`.
  - `test_ollama_generation_model`: con `llm_provider="ollama", ollama_model="llama3.2:3b"` → `generation_model == "llama3.2:3b"`.
  - `test_invalid_provider_rejected`: `LLM_PROVIDER=foo` por `monkeypatch.setenv` → `pydantic.ValidationError`.
  - `test_make_ollama_client_config`: `str(c.base_url) == "http://localhost:11434/v1/"`, `c.api_key == "ollama"`, `c.max_retries == 0`, `c.timeout == 300`; con base `http://h:1/` no duplica la barra.
  - `test_make_chat_client_cloud_uses_make_openai`: `monkeypatch.setattr(api, "make_openai", lambda wrapper=None: sentinel)` → `api.make_chat_client(settings) is sentinel`.
  - `test_make_chat_client_ollama_applies_wrapper`: el wrapper recibe el cliente Ollama.
  - `test_graph_uses_generation_model`: con `FakeOpenAI` y settings `ollama`/`llama3.2:3b`, las llamadas de chat del grafo llevan `model == "llama3.2:3b"`.
  - `test_warm_up_calls_chat_once`: un fake con `chat.completions.create` registra 1 llamada con `max_tokens=1`.
- [ ] **Step 2:** `uv run pytest tests/test_llm_provider.py -q` → FAIL (import).
- [ ] **Step 3:** implementar. `api.get_openai` llama `make_chat_client(get_settings(), wrapper)`; `make_chat_client` devuelve `make_openai(wrapper)` (búsqueda en globals del módulo) con `cloud`, y `make_ollama_client` con `ollama`. `graph.py`: `settings.chat_model` → `settings.generation_model` en los dos nodos.
- [ ] **Step 4:** `uv run pytest tests/test_llm_provider.py tests/test_api.py tests/agent -q` → PASS.

### Task 2: JSON mal formado → `StructuredOutputError`

**Files:**
- Modify: `src/docs_agent/llm.py`, `src/docs_agent/agent/classify.py:47`, `src/docs_agent/rag/answer.py:75`
- Test: `tests/agent/test_classify.py`, `tests/rag/test_answer.py`, `tests/test_api.py`

**Interfaces:**
- Produces: `llm.StructuredOutputError(Exception)` con atributos `node: str` (`"classify"|"answer"`) y `cause: str` (nombre del tipo original); `str(exc) == f"{node}:{cause}"`.

- [ ] **Step 1: tests que fallan:**
  - `test_classify_invalid_json_raises_structured_error`: un cliente cuyo `parse` levanta un `pydantic.ValidationError` real (de `Classification.model_validate_json("{")`) → `StructuredOutputError` con `node == "classify"`, `cause == "ValidationError"` y un `WARNING` en `caplog`.
  - `test_answer_invalid_json_raises_structured_error`: igual con `node == "answer"`.
  - `test_length_error_is_not_wrapped`: `openai.LengthFinishReasonError` sale tal cual (sigue siendo `OpenAIError`).
  - `test_structured_error_is_not_openai_error`: `not issubclass(StructuredOutputError, openai.OpenAIError)`.
- [ ] **Step 2:** correr → FAIL.
- [ ] **Step 3:** `try: resp = client.chat.completions.parse(...) except pydantic.ValidationError as exc: logger.warning(...); raise StructuredOutputError(node, type(exc).__name__) from exc` en los dos nodos.
- [ ] **Step 4:** `uv run pytest tests/agent tests/rag tests/test_api.py -q` → PASS.

### Task 3: Evaluación con proveedor

**Files:**
- Modify: `scripts/evaluate.py`
- Test: `tests/test_evaluate.py`

**Interfaces:**
- Consumes: Task 1 (`make_chat_client`, `make_ollama_client`, `warm_up`, `generation_model`), Task 2 (`StructuredOutputError`).
- Produces: `run_cases(..., judge_client=None, question_timeout_s: float = 0)` (sin `judge_client`, usa `client`: los tests existentes no cambian); fila nueva `error_detail: str | None`; errores `"StructuredOutputError"`, `"QuestionTimeout"`, `"ContextTruncated"`; `build_run_info(..., question_timeout_s=0)` agrega `llm_provider`, `generation_model`, `question_timeout_s`, `platform`; CLI `--label`, `--question-timeout` (por defecto 300).

- [ ] **Step 1: tests que fallan:**
  - `test_structured_error_marks_case_and_continues`: un caso con un cliente que levanta `StructuredOutputError("classify","ValidationError")` → `row["error"] == "StructuredOutputError"`, `row["error_detail"] == "classify:ValidationError"`, el caso siguiente corre.
  - `test_judge_uses_judge_client`: grafo con un `FakeOpenAI` y juez con otro; el de generación no recibe ninguna llamada con `_JudgeOutput`, el del juez sí.
  - `test_question_timeout_marks_case`: grafo que tarda más que `question_timeout_s=0.05` → `"QuestionTimeout"`, `latency_ms` ≈ 50 (±tolerancia).
  - `test_question_timeout_waits_for_orphan_outside_timer`: el caso que vence termina su trabajo antes de que empiece el siguiente (orden de eventos registrado) y la latencia del siguiente no incluye esa espera.
  - `test_ollama_chat_cost_is_zero`: settings `ollama` → `row["cost_usd"]` = solo embeddings; `judge_cost_usd` > 0 con tarifas de la nube.
  - `test_context_truncated_marks_case`: settings `ollama` con `ollama_context_length=150` y fake con `prompt_tokens=100+` que llega a 150−32 → `"ContextTruncated"`.
  - `test_run_info_records_provider`: `llm_provider`, `generation_model`, `question_timeout_s`, `platform` en `run`.
  - `test_main_label_names_output`: `--label cloud` → `<día>-cloud.json`.
- [ ] **Step 2:** correr → FAIL.
- [ ] **Step 3:** implementar. Timeout dentro de `invoke`: `task = asyncio.ensure_future(graph.ainvoke(...))`, `done, _ = await asyncio.wait({task}, timeout=T or None)`; si no terminó, guarda `timing["ms"]`, espera la tarea fuera del cronómetro (suprimiendo su excepción) y levanta `QuestionTimeout`. Costo del grafo con `settings.model_copy(update={"price_chat_input_per_mtok": 0, "price_chat_output_per_mtok": 0})` si `ollama`. `ContextTruncated` si `max(classifier_prompt_tokens, prompt_tokens) >= ollama_context_length - 32`. En `main`: `gen_client = make_chat_client(settings, wrapper)`, `judge_client = make_openai(wrapper)`; en `_run`, `warm_up(gen_client, settings.generation_model)` antes de `run_cases` si `ollama`.
- [ ] **Step 4:** `uv run pytest tests/test_evaluate.py -q` → PASS.

### Task 4: Comparación de proveedores

**Files:**
- Create: `src/docs_agent/evaluation/provider_compare.py`, `scripts/compare_providers.py`
- Test: `tests/evaluation/test_provider_compare.py`

**Interfaces:**
- Consumes: JSON de `write_outputs` (`run`, `cases`).
- Produces: `summarize(payload: dict, threshold: float) -> dict` con `route_ok`, `route_ok_es`, `route_ok_en`, `n`, `false_no_se`, `invented` (con `invented_by_cause: dict[str,int]` de `should_be_no_se`, `no_valid_citation`, `unsupported_claim`, `no_expected_url`), `errors_by_type`, `es_failures_by_stage` (`error`, `classifier`, `translation_search`, `answer`), `latency_p50_ms`, `latency_p95_ms`, `cost_per_1000_usd`; `render_table(summaries: list[tuple[str, dict]]) -> str` (Markdown). CLI: `python scripts/compare_providers.py <json>... --out <md>`.

- [ ] **Step 1: tests que fallan** con filas sintéticas:
  - `test_errors_count_as_failures_over_n`: 3 casos, uno con `error` → `route_ok == 2` de `n == 3`... con el erróneo esperado `answer` → `route_ok` lo cuenta como fallo.
  - `test_route_ok_by_language`.
  - `test_invented_causes`: un caso por causa; un caso con dos causas cuenta una vez en `invented` y en ambas causas.
  - `test_es_stage_classifier_for_empty_expected_urls`: español, `expected_route="no_se"`, respondió → `classifier`.
  - `test_es_stage_translation_search` (distancia > umbral) y `test_es_stage_answer` (página esperada recuperada bajo el umbral, respuesta inventada).
  - `test_cost_per_1000` = media de `cost_usd` × 1000 (sin juez).
  - `test_render_table_has_one_column_per_model`.
- [ ] **Step 2:** correr → FAIL.
- [ ] **Step 3:** implementar; percentiles con el mismo método que `metrics.py` (reusar su helper si existe).
- [ ] **Step 4:** `uv run pytest -q` (suite completa) → PASS; mostrar el resultado al dueño. **Fin del Paso 1.**

### Task 5: Corridas (Pasos 2 y 3 del dueño; sin código)

- [ ] Comandos de instalación de Ollama + `OLLAMA_CONTEXT_LENGTH=8192` + `ollama pull llama3.2:3b` → esperar confirmación.
- [ ] `docker start docs-agent-langgraph-mcp-db-1`; contar chunks y fuentes del corpus `0.162.0` y comparar con 1 128 fragmentos / 1 070 secciones. Si no coincide: parar y proponer.
- [ ] Humo con `llama3.2:3b`: 1 válida en español, 1 válida en inglés, 1 "no sé" (`--only`), con `DATABASE_URL` local en la línea de comando. Reportar tiempo de cada una y estimación para 30. Esperar decisión.
- [ ] Corridas completas: nube (`--label cloud`), `llama3.2:3b`, y `qwen2.5:7b` si el dueño lo aprueba.

### Task 6: Reporte (Paso 4)

- [ ] `scripts/compare_providers.py` → tabla; `docs/local-vs-cloud.md` (tabla, hardware, versión de Ollama, 3 ejemplos con traducción y distancia, conclusión honesta); sección en `README.md`; D42 en `docs/decisiones.md`.
- [ ] Apagar `docs-agent-langgraph-mcp-db-1` o preguntar.
