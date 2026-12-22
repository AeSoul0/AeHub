"""
@file evals/run_perf.py
@description Command line entry of the performance measure (Z9, ADR-076).

    python evals/run_perf.py                     RAM, CPU and the times of Z1 (CI gate)
    python evals/run_perf.py --report perf.json  also the JSON report

The measure lives in backend/app/evaluation/perf.py: the real engine with a
model that answers at once, no database, network or API key.
"""

from __future__ import annotations

import sys

if __package__:
    from .cli_setup import configure
else:
    from cli_setup import configure


def main() -> int:
    configure(checker=True)

    from app.evaluation.perf import run

    return run(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
