"""
@file evals/run_tool_choice.py
@description Command line entry of the tool choice benchmark (Z8, ADR-073).

    python evals/run_tool_choice.py                       report only (the floor applies)
    python evals/run_tool_choice.py --baseline evals/tool_choice_baseline.json
                                                        release gate (CI)
    python evals/run_tool_choice.py --baseline evals/tool_choice_baseline.json --update-baseline
                                                        record a new baseline

The benchmark lives in backend/app/evaluation/tool_choice.py: the product's
skills and skill index, no database, network or API key.
"""

from __future__ import annotations

import sys

if __package__:
    from .cli_setup import configure
else:
    from cli_setup import configure


def main() -> int:
    configure()

    from app.evaluation.tool_choice import run

    return run(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
