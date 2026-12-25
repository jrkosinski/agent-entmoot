"""Agents in conversation at a set pace, with a transcript of what each said and did.

A moot is a conversation spec: who takes part, who speaks when, how fast, and when it stops. The
scheduler turns the participants, hands each the conversation so far, and writes every turn to a
JSONL transcript that `render` turns into Markdown.

    spec = read_moot("examples/hello/moot.yaml")
    outcome = run(spec, Transcript(Path("hello.jsonl")))
"""

from __future__ import annotations

from importlib.metadata import version

from .moot import Outcome, StopRequested, run
from .spec import MootSpec, MootSpecError, Participant, Stop, parse_moot, read_moot
from .transcript import Record, Transcript, render

__version__ = version("council-of-the-wise")

__all__ = [
    "MootSpec",
    "MootSpecError",
    "Outcome",
    "Participant",
    "Record",
    "Stop",
    "StopRequested",
    "Transcript",
    "__version__",
    "parse_moot",
    "read_moot",
    "render",
    "run",
]
