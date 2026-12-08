"""Tabla comparativa del modelo que genera (D42) a partir de corridas de `scripts/evaluate.py`.

Uso: `uv run python scripts/compare_providers.py eval/results/<día>-cloud.json eval/results/<día>-llama3.2-3b.json
--out <tabla.md>`. Los casos con error cuentan como fallo (ver `docs_agent.evaluation.provider_compare`).
"""

import argparse
import json
import sys
from pathlib import Path

from docs_agent.evaluation.provider_compare import render_table, summarize


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compara corridas de evaluate.py (nube vs. Ollama).")
    parser.add_argument("runs", nargs="+", type=Path, help="JSON de eval/results, en el orden de las columnas")
    parser.add_argument("--out", type=Path, help="archivo Markdown de salida (por defecto, stdout)")
    args = parser.parse_args(argv)
    summaries = []
    for path in args.runs:
        data = json.loads(path.read_text(encoding="utf-8"))
        s = summarize(data, data["run"]["threshold"])
        summaries.append((s["model"], s))
    table = render_table(summaries)
    if args.out:
        args.out.write_text(table, encoding="utf-8")
    else:
        sys.stdout.reconfigure(encoding="utf-8")
        print(table, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
