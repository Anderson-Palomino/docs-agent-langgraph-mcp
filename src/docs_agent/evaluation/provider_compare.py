"""Comparación del modelo que genera (nube vs. Ollama, D42) a partir de los JSON de `scripts/evaluate.py`.

A diferencia de `compute_metrics`, aquí **los casos con error cuentan como fallo** sobre el total: un JSON mal formado,
un timeout o un prompt recortado son fallos del modelo local, no casos que se excluyen.
"""

from docs_agent.evaluation.metrics import percentile, url_matches

STAGES = ("error", "classifier", "translation_search", "answer")
CAUSES = ("should_be_no_se", "no_valid_citation", "unsupported_claim", "no_expected_url")


def _route_ok(c: dict) -> bool:
    if c.get("error") or c.get("route") is None:
        return False
    if c["expected_route"] == "either":  # D38, igual que `compute_metrics`: respondido, solo si cita una esperada
        return c["route"] == "no_se" or any(
            url_matches(ci, e) for ci in c.get("citations") or [] for e in c.get("expected_urls") or []
        )
    return c["route"] == c["expected_route"]


def invented_causes(c: dict) -> list[str]:
    """Por qué una respuesta cuenta como inventada (vacía si no respondió, si hubo error o si está bien)."""
    if c.get("error") or c.get("route") != "answer":
        return []
    causes = []
    if c["expected_route"] == "no_se":
        causes.append("should_be_no_se")
    if not c.get("grounded"):
        causes.append("no_valid_citation")
    claims = (c.get("judge") or {}).get("claims") or []
    if any(not cl.get("supported") for cl in claims):
        causes.append("unsupported_claim")
    expected = c.get("expected_urls") or []
    if expected and not any(url_matches(ci, e) for ci in c.get("citations") or [] for e in expected):
        causes.append("no_expected_url")
    return causes


def failure_stage(c: dict, threshold: float) -> str | None:
    """Dónde se perdió un caso (None si no es fallo): error → clasificador → traducción/búsqueda → respuesta."""
    if c.get("error"):
        return "error"
    if _route_ok(c) and not invented_causes(c):
        return None
    if c.get("reason") == "out_of_domain" or (c["expected_route"] == "no_se" and c.get("route") == "answer"):
        return "classifier"
    best = c.get("best_distance")
    expected = c.get("expected_urls") or []
    retrieved = c.get("retrieved_urls") or []
    found = any(url_matches(r, e) for r in retrieved for e in expected)
    if best is None or best > threshold or (expected and not found):
        return "translation_search"
    return "answer"


def summarize(payload: dict, threshold: float) -> dict:
    cases = payload["cases"]
    es = [c for c in cases if c["lang"] == "es"]
    en = [c for c in cases if c["lang"] == "en"]
    errors: dict[str, int] = {}
    for c in cases:
        if c.get("error"):
            key = c["error"]
            if key in ("StructuredOutputError", "ContextTruncated") and c.get("error_detail"):
                key = f"{key} ({c['error_detail'].split(':', 1)[0]})"  # el nodo: classify | answer
            errors[key] = errors.get(key, 0) + 1
    by_cause = {k: 0 for k in CAUSES}
    invented = 0
    for c in cases:
        causes = invented_causes(c)
        invented += bool(causes)
        for k in causes:
            by_cause[k] += 1
    stages = {k: 0 for k in STAGES}
    for c in es:
        stage = failure_stage(c, threshold)
        if stage:
            stages[stage] += 1
    latencies = [c["latency_ms"] for c in cases if c.get("latency_ms") is not None]
    return {
        "model": payload["run"].get("generation_model") or payload["run"].get("chat_model"),
        "aborted": payload["run"].get("aborted"),
        "judge": payload["run"].get("judge", True),
        "n": len(cases),
        "route_ok": sum(_route_ok(c) for c in cases),
        "n_es": len(es),
        "route_ok_es": sum(_route_ok(c) for c in es),
        "n_en": len(en),
        "route_ok_en": sum(_route_ok(c) for c in en),
        "false_no_se": sum(
            1 for c in cases if not c.get("error") and c["expected_route"] == "answer" and c.get("route") == "no_se"
        ),
        "invented": invented,
        "invented_by_cause": by_cause,
        "errors_by_type": errors,
        "es_failures_by_stage": stages,
        "latency_p50_ms": percentile(latencies, 50),
        "latency_p95_ms": percentile(latencies, 95),
        "cost_per_1000_usd": (sum(c.get("cost_usd") or 0.0 for c in cases) / len(cases) * 1000) if cases else 0.0,
    }


def _ms(v) -> str:
    return "—" if v is None else f"{v / 1000:.1f} s"


def _run_status(s: dict) -> str:
    """Una corrida abortada o sin juez no es comparable: se ve en la tabla, no se esconde."""
    state = f"abortada ({s['aborted']})" if s.get("aborted") else "completa"
    return f"{state}, {'con juez' if s.get('judge', True) else 'sin juez'}"


def render_table(summaries: list[tuple[str, dict]]) -> str:
    """Tabla Markdown: una fila por métrica y una columna por modelo."""
    rows = [
        ("Corrida", _run_status),
        ("Rutas correctas", lambda s: f"{s['route_ok']}/{s['n']}"),
        ("Rutas correctas en español", lambda s: f"{s['route_ok_es']}/{s['n_es']}"),
        ("Rutas correctas en inglés", lambda s: f"{s['route_ok_en']}/{s['n_en']}"),
        ("Falsos \"no sé\"", lambda s: str(s["false_no_se"])),
        ("Respuestas inventadas", lambda s: str(s["invented"])),
        ("· debía decir \"no sé\"", lambda s: str(s["invented_by_cause"]["should_be_no_se"])),
        ("· sin cita válida", lambda s: str(s["invented_by_cause"]["no_valid_citation"])),
        ("· afirmación no apoyada (juez)", lambda s: str(s["invented_by_cause"]["unsupported_claim"])),
        ("· citó otra página que la esperada", lambda s: str(s["invented_by_cause"]["no_expected_url"])),
        ("Errores", lambda s: ", ".join(f"{k} {v}" for k, v in sorted(s["errors_by_type"].items())) or "0"),
        ("Fallos en español: error / clasificador / búsqueda / respuesta",
         lambda s: " / ".join(str(s["es_failures_by_stage"][k]) for k in STAGES)),
        ("Latencia p50 / p95 por pregunta", lambda s: f"{_ms(s['latency_p50_ms'])} / {_ms(s['latency_p95_ms'])}"),
        ("Costo API por 1 000 preguntas (sin juez)", lambda s: f"US${s['cost_per_1000_usd']:.2f}"),
    ]
    names = [name for name, _ in summaries]
    lines = ["| Métrica | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    for label, fmt in rows:
        lines.append(f"| {label} | " + " | ".join(fmt(s) for _, s in summaries) + " |")
    return "\n".join(lines) + "\n"
