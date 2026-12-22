"""
@file tests/fixtures/fake_program.py
@description A stand-in for the programs the PC tools start (PowerShell,
rundll32, an app): a real process that records the arguments it received,
exactly, and acts as the tests ask (Z8, ADR-075).

FAKE_PROGRAM_LOG names the JSON-lines file to append to; FAKE_PROGRAM_MODE
is "ok" (default), "fail" (an error on stderr, exit 3) or "hang". A
PowerShell screenshot script makes it write a PNG where the script saves.
"""

import json
import os
import re
import sys
import time

arguments = sys.argv[1:]
with open(os.environ["FAKE_PROGRAM_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps({"argv": arguments, "pid": os.getpid()}) + "\n")

mode = os.environ.get("FAKE_PROGRAM_MODE", "ok")
if mode == "fail":
    sys.stderr.write("Access is denied.\n")
    sys.exit(3)
if mode == "hang":
    time.sleep(60)

for argument in arguments:
    saved = re.search(r"\$image\.Save\('((?:[^']|'')+)'", argument)
    if saved:
        with open(saved.group(1).replace("''", "'"), "wb") as image:
            image.write(b"\x89PNG\r\n\x1a\n")
