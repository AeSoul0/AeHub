"""
@file tests/unit/test_output_compactor.py
@description Tool and terminal output without its noise (ADR-087): fewer
tokens, the same facts.
"""

from __future__ import annotations

from app.agent_engine.context import estimate_tokens
from app.core.output_compactor import HEAD_LINES, TAIL_LINES, compact_output


def test_colours_progress_bars_and_blank_runs_go():
    raw = (
        "\x1b[32mCollecting requests\x1b[0m\n"
        "Downloading  10%\rDownloading  55%\rDownloading 100%\n"
        "\n\n\n\n"
        "\x1b]8;;https://example.org\x1b\\link\x1b]8;;\x1b\\   \n"
        "Successfully installed requests-2.32.3\n"
    )
    assert compact_output(raw) == (
        "Collecting requests\nDownloading 100%\n\nlink\nSuccessfully installed requests-2.32.3\n"
    )


def test_a_line_repeated_in_a_row_is_written_once_with_its_count():
    raw = "start\n" + "WARNING: retrying connection\n" * 6 + "done\n"
    out = compact_output(raw)
    assert out.count("WARNING: retrying connection") == 1
    assert "[... the line above 5 more times]" in out
    # Two in a row is still how it was.
    assert compact_output("a\nb\nb\nc") == "a\nb\nb\nc"


def test_a_long_output_keeps_its_start_its_problems_and_its_end():
    lines = [f"PASSED tests/test_{number}.py::test_ok" for number in range(400)]
    lines[200] = "FAILED tests/test_200.py::test_payment - AssertionError: 41 != 42"
    raw = "\n".join(lines)

    out = compact_output(raw, max_chars=4_000)

    assert out.startswith("PASSED tests/test_0.py::test_ok")
    assert out.rstrip().endswith("PASSED tests/test_399.py::test_ok")
    # The failure and the lines around it reach the model, word for word.
    assert "FAILED tests/test_200.py::test_payment - AssertionError: 41 != 42" in out
    assert "test_199.py" in out and "test_201.py" in out
    assert "lines omitted; the whole output stays in the run's record" in out
    kept = [line for line in out.splitlines() if line.startswith(("PASSED", "FAILED"))]
    assert len(kept) == HEAD_LINES + TAIL_LINES + 3
    # The tokens it saves.
    assert estimate_tokens(out) < estimate_tokens(raw) / 3


def test_never_worse():
    # Clean, short and exact: it goes as it was.
    for text in ("", "42", '{"a": 1,\n "b": [1, 2, 3]}', "riga uno\nriga due\n"):
        assert compact_output(text) == text
    # A short output is never cut, whatever the limit.
    short = "\n".join(f"riga {number}" for number in range(HEAD_LINES + TAIL_LINES))
    assert compact_output(short, max_chars=10) == short


def test_numbers_and_data_rows_are_never_merged():
    # Rows that look alike are data: only identical lines are folded.
    rows = "\n".join(f"{number},{number * 3},{number * 7}" for number in range(50))
    assert compact_output(rows) == rows


def test_an_install_log_shrinks_and_keeps_its_result():
    raw = (
        "".join(
            f"\x1b[1mCollecting package-{number}\x1b[0m\n  Downloading package_{number}.whl (1.2 MB)\n"
            + "".join(f"\r     |{'█' * step}{' ' * (20 - step)}| {step * 5}%" for step in range(21))
            + "\n"
            for number in range(60)
        )
        + "ERROR: Could not find a version that satisfies the requirement missing-pkg\n"
    )

    out = compact_output(raw, max_chars=6_000)

    assert "ERROR: Could not find a version that satisfies the requirement missing-pkg" in out
    assert "\x1b" not in out and "\r" not in out
    assert estimate_tokens(out) < estimate_tokens(raw) / 4


def test_the_guardrail_keeps_a_failure_in_the_middle_of_a_long_output():
    # ADR-087: the 10,000-character cap used to keep only the start of a
    # long log; it now compacts first, after the secrets are redacted.
    from app.core.guardrails import MAX_TOOL_OUTPUT_CHARS, ToolGuardrail

    bars = "".join(f"\r  |{'#' * step}{' ' * (20 - step)}| {step * 5}%" for step in range(21))
    half = "".join(f"\x1b[1mCollecting package-{n}\x1b[0m\n{bars}\n" for n in range(40))
    raw = half + "ERROR: Could not find a version that satisfies missing-pkg\n" + half + "token sk-" + "a" * 40 + "\n"
    assert len(raw) > MAX_TOOL_OUTPUT_CHARS

    out = str(ToolGuardrail.validate_post_execution("run_build", raw))

    assert "ERROR: Could not find a version that satisfies missing-pkg" in out
    assert len(out) <= MAX_TOOL_OUTPUT_CHARS
    assert "\x1b[" not in out
    # Secrets are redacted before anything else.
    assert "sk-" + "a" * 40 not in out

    # Short output is untouched.
    assert ToolGuardrail.validate_post_execution("run_build", "ok") == "ok"
