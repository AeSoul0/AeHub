"""
@file evals/run_retrieval.py
@description Command line entry of the retrieval benchmark (Z7, ADR-068).

    python evals/run_retrieval.py                       report only (floors apply)
    python evals/run_retrieval.py --baseline evals/retrieval_baseline.json
                                                        release gate (CI)
    python evals/run_retrieval.py --baseline evals/retrieval_baseline.json --update-baseline
                                                        record a new baseline
    python evals/run_retrieval.py --embedder st         the real embedding model

The benchmark lives in backend/app/evaluation/retrieval.py and needs no
database, network or API key with the default "hash" embedder.
"""

from __future__ import annotations

import sys

if __package__:
    from .cli_setup import configure
else:
    from cli_setup import configure


def main() -> int:
    configure()

    from app.evaluation.retrieval import run

    return run(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
