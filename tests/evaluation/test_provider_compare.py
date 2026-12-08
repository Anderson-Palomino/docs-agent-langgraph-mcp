"""Comparación nube vs. Ollama (D42): sobre todos los casos, con los errores contados como fallo."""

import pytest

from docs_agent.evaluation.provider_compare import render_table, summarize

T = 0.52
URL = "https://fastapi.tiangolo.com/tutorial/body/"


def case(**kw) -> dict:
    base = {
        "id": "g00", "lang": "en", "expected_route": "answer", "expected_urls": [URL], "route": "answer",
        "reason": None, "best_distance": 0.3, "retrieved_urls": [URL], "citations": [URL], "grounded": True,
        "judge": {"claims": [{"text": "c", "supported": True}]}, "latency_ms": 1000.0, "cost_usd": 0.001,
        "error": None, "error_detail": None,
    }
    base.update(kw)
    return base


def payload(*cases) -> dict:
    return {"run": {"generation_model": "m"}, "cases": list(cases)}


def test_errors_count_as_failures_over_n():
    s = summarize(payload(case(), case(id="g02"), case(id="g03", error="StructuredOutputError", route=None,
                                                    error_detail="classify:ValidationError")), T)
    assert (s["route_ok"], s["n"]) == (2, 3)
    assert s["errors_by_type"] == {"StructuredOutputError (classify)": 1}


def test_context_truncated_with_route_is_still_a_failure():
    s = summarize(payload(case(error="ContextTruncated", error_detail="answer:8170")), T)
    assert s["route_ok"] == 0 and s["invented"] == 0


def test_route_ok_by_language():
    s = summarize(payload(case(lang="es"), case(lang="es", route="no_se", reason="out_of_domain"), case(lang="en")), T)
    assert (s["route_ok_es"], s["n_es"], s["route_ok_en"], s["n_en"]) == (1, 2, 1, 1)


def test_either_route_accepts_both():
    s = summarize(payload(case(expected_route="either", route="no_se", reason="insufficient_context")), T)
    assert s["route_ok"] == 1


def test_false_no_se():
    s = summarize(payload(case(route="no_se", reason="insufficient_context", best_distance=0.6)), T)
    assert s["false_no_se"] == 1


def test_invented_causes():
    s = summarize(payload(
        case(id="a", expected_route="no_se", expected_urls=[]),
        case(id="b", citations=[], grounded=False),
        case(id="c", judge={"claims": [{"text": "x", "supported": False}]}),
        case(id="d", citations=["https://fastapi.tiangolo.com/other/"]),
        case(id="e", citations=[], grounded=False, judge={"claims": [{"text": "x", "supported": False}]}),
        case(id="ok"),
    ), T)
    assert s["invented"] == 5
    assert s["invented_by_cause"] == {
        "should_be_no_se": 1, "no_valid_citation": 2, "unsupported_claim": 2, "no_expected_url": 3,
    }


def test_es_stage_classifier_for_empty_expected_urls():
    s = summarize(payload(case(lang="es", expected_route="no_se", expected_urls=[], citations=[URL])), T)
    assert s["es_failures_by_stage"]["classifier"] == 1


def test_es_stage_classifier_cut_valid_question():
    s = summarize(payload(case(lang="es", route="no_se", reason="out_of_domain")), T)
    assert s["es_failures_by_stage"]["classifier"] == 1


def test_es_stage_translation_search():
    s = summarize(payload(case(lang="es", route="no_se", reason="insufficient_context", best_distance=0.6)), T)
    assert s["es_failures_by_stage"]["translation_search"] == 1


def test_es_stage_translation_search_when_expected_page_not_retrieved():
    s = summarize(payload(case(lang="es", retrieved_urls=["https://x/"], citations=["https://x/"])), T)
    assert s["es_failures_by_stage"]["translation_search"] == 1


def test_es_stage_answer():
    s = summarize(payload(case(lang="es", judge={"claims": [{"text": "x", "supported": False}]})), T)
    assert s["es_failures_by_stage"] == {"error": 0, "classifier": 0, "translation_search": 0, "answer": 1}


def test_es_stage_error():
    s = summarize(payload(case(lang="es", error="QuestionTimeout", route=None)), T)
    assert s["es_failures_by_stage"]["error"] == 1


def test_latency_and_cost_per_1000():
    s = summarize(payload(case(latency_ms=100.0, cost_usd=0.001), case(latency_ms=300.0, cost_usd=0.003)), T)
    assert (s["latency_p50_ms"], s["cost_per_1000_usd"]) == (200.0, pytest.approx(2.0))


def test_render_table_has_one_column_per_model():
    a = summarize(payload(case()), T)
    b = summarize(payload(case(route="no_se", reason="insufficient_context")), T)
    md = render_table([("gpt-4.1-mini", a), ("llama3.2:3b", b)])
    header = md.splitlines()[0]
    assert header.count("|") == 4 and "gpt-4.1-mini" in header and "llama3.2:3b" in header
    assert "Rutas correctas" in md and "1/1" in md and "0/1" in md


def test_cli_writes_table(tmp_path):
    import importlib.util
    import json
    from pathlib import Path

    script = Path(__file__).resolve().parents[2] / "scripts" / "compare_providers.py"
    spec = importlib.util.spec_from_file_location("compare_providers", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    files = []
    for name, route in (("cloud", "answer"), ("local", "no_se")):
        p = tmp_path / f"{name}.json"
        data = payload(case(route=route, reason=None if route == "answer" else "insufficient_context"))
        data["run"].update(generation_model=name, threshold=0.52)
        p.write_text(json.dumps(data), encoding="utf-8")
        files.append(str(p))
    out = tmp_path / "t.md"
    assert mod.main([*files, "--out", str(out)]) == 0
    md = out.read_text(encoding="utf-8")
    assert "| Métrica | cloud | local |" in md and "1/1" in md and "0/1" in md


def test_errors_broken_down_by_node():
    s = summarize(payload(
        case(id="a", error="StructuredOutputError", error_detail="classify:ValidationError", route=None),
        case(id="b", error="StructuredOutputError", error_detail="answer:ValidationError", route=None),
        case(id="c", error="ContextTruncated", error_detail="answer:8170"),
        case(id="d", error="QuestionTimeout", error_detail="300s", route=None),
    ), T)
    assert s["errors_by_type"] == {
        "StructuredOutputError (classify)": 1, "StructuredOutputError (answer)": 1,
        "ContextTruncated (answer)": 1, "QuestionTimeout": 1,
    }


def test_table_flags_partial_or_unjudged_runs():
    full = payload(case())
    full["run"].update(aborted=None, judge=True)
    partial = payload(case())
    partial["run"].update(aborted="budget", judge=False)
    md = render_table([("a", summarize(full, T)), ("b", summarize(partial, T))])
    row = next(line for line in md.splitlines() if line.startswith("| Corrida"))
    assert "completa, con juez" in row and "abortada (budget), sin juez" in row


def test_either_answered_needs_expected_citation_like_compute_metrics():
    # D38: un `either` respondido solo es ruta correcta si cita una `expected_url` (igual que `compute_metrics`).
    s = summarize(payload(case(expected_route="either", citations=["https://fastapi.tiangolo.com/other/"])), T)
    assert s["route_ok"] == 0
    s = summarize(payload(case(expected_route="either")), T)
    assert s["route_ok"] == 1
