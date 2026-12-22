"""
@file evals/run_evals.py
@description Command line entry of the agent evaluation suite (roadmap M7).

    python evals/run_evals.py                          offline run, report only
    python evals/run_evals.py --baseline evals/baseline.json
                                                       release gate (CI)
    python evals/run_evals.py --baseline evals/baseline.json --update-baseline
                                                       record a new baseline
    python evals/run_evals.py --live                   use the configured models

The suite itself lives in backend/app/evaluation. The offline run needs no
database, network or API key: the engine runs on an in-memory database and
the model is scripted.
"""

from __future__ import annotations

import sys

if __package__:
    from .cli_setup import configure
else:
    from cli_setup import configure


def main() -> int:
    configure(live="--live" in sys.argv, checker=True)

    from app.evaluation.engine import run

    return run(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
