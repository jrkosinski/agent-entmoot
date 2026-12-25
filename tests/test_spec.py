"""Reading moot specs."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from agent_commons import Capability

from conftest import EXAMPLES
from council_of_the_wise import MootSpec, MootSpecError, Participant, Stop, parse_moot, read_moot
from council_of_the_wise.spec import DEFAULT_CUT_ACTIONS_AT, DEFAULT_FAILURES_IN_A_ROW

WHOLE = "'failures_in_a_row' must be a whole number, one or more"
CHARACTERS = "'cut_actions_at' must be a whole number of characters, one or more"

MINIMAL = {
    "name": "m",
    "opening": "Begin.",
    "participants": [{"agent": "a.yaml"}],
    "stop": {"turns": 3},
}


def test_minimal_moot_gets_the_defaults() -> None:
    spec = parse_moot(MINIMAL)
    assert spec == MootSpec(
        name="m",
        opening="Begin.",
        participants=(Participant(Path("a.yaml")),),
        stop=Stop(turns=3),
    )
    assert spec.host == "host"
    assert spec.order == "round-robin"
    assert spec.pace == 0.0
    assert spec.on_error == "stop"
    assert spec.failures_in_a_row == DEFAULT_FAILURES_IN_A_ROW
    assert spec.cut_actions_at == DEFAULT_CUT_ACTIONS_AT


def test_full_moot_is_read(tmp_path: Path) -> None:
    spec = parse_moot(
        {
            **MINIMAL,
            "host": "chair",
            "participants": [
                {"agent": "a.yaml", "name": "alpha", "tools": [{"MCP": {"id": "pod"}}]},
                {"agent": "/abs/b.yaml"},
            ],
            "pace": 2,
            "stop": {"turns": 9, "phrase": "Goodbye"},
            "on_error": "continue",
            "failures_in_a_row": 2,
            "cut_actions_at": 500,
        },
        path=tmp_path / "moot.yaml",
    )
    assert spec.host == "chair"
    assert spec.participants == (
        Participant(tmp_path / "a.yaml", "alpha", (Capability("MCP", {"id": "pod"}),)),
        Participant(Path("/abs/b.yaml")),
    )
    assert spec.pace == 2.0
    assert spec.stop == Stop(turns=9, phrase="Goodbye")
    assert spec.on_error == "continue"
    assert spec.failures_in_a_row == 2
    assert spec.cut_actions_at == 500
    assert spec.path == tmp_path / "moot.yaml"


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ([], "the moot must be a mapping"),
        ({**MINIMAL, "pase": 1}, "keys this package doesn't know: pase"),
        ({**MINIMAL, "name": ""}, "the moot needs 'name'"),
        ({k: v for k, v in MINIMAL.items() if k != "opening"}, "the moot needs 'opening'"),
        ({**MINIMAL, "participants": []}, "'participants' must be a list with at least one"),
        ({**MINIMAL, "participants": "a.yaml"}, "'participants' must be a list"),
        ({**MINIMAL, "participants": [{"agnt": "a"}]}, r"participants\[0\] has keys"),
        ({**MINIMAL, "participants": [{"agent": ""}]}, r"participants\[0\] needs 'agent'"),
        ({**MINIMAL, "participants": [{"agent": "a", "name": 1}]}, r"needs 'name'"),
        ({**MINIMAL, "participants": [{"agent": "a", "tools": "x"}]}, r"tools must be a list"),
        ({**MINIMAL, "participants": [{"agent": "a", "tools": [{"A": 1, "B": 2}]}]}, "tools:"),
        ({**MINIMAL, "pace": -1}, "'pace' must be a number"),
        ({**MINIMAL, "pace": True}, "'pace' must be a number"),
        ({k: v for k, v in MINIMAL.items() if k != "stop"}, "needs 'stop'"),
        ({**MINIMAL, "stop": {}}, "'stop.turns' must be a whole number"),
        ({**MINIMAL, "stop": {"turns": 0}}, "'stop.turns' must be a whole number"),
        ({**MINIMAL, "stop": {"turns": 2, "phrse": "x"}}, "'stop' has keys"),
        ({**MINIMAL, "stop": {"turns": 2, "phrase": ""}}, "'stop' needs 'phrase'"),
        ({**MINIMAL, "order": "free"}, "'order' must be one of round-robin"),
        ({**MINIMAL, "on_error": "retry"}, "'on_error' must be one of stop, continue"),
        *(
            ({**MINIMAL, "on_error": "continue", "failures_in_a_row": bad}, WHOLE)
            for bad in (0, -1, True, "3", 2.5)
        ),
        ({**MINIMAL, "failures_in_a_row": 2}, "'failures_in_a_row' is for on_error: continue"),
        *(({**MINIMAL, "cut_actions_at": bad}, CHARACTERS) for bad in (0, -1, True, "x", 2.5)),
        (
            {**MINIMAL, "on_error": "stop", "failures_in_a_row": 2},
            "'failures_in_a_row' is for on_error: continue",
        ),
    ],
)
def test_bad_moots_are_refused(data: object, message: str) -> None:
    with pytest.raises(MootSpecError, match=message):
        parse_moot(data)


def test_a_spec_built_in_code_is_checked_too() -> None:
    spec = parse_moot(MINIMAL)
    with pytest.raises(MootSpecError, match=WHOLE):
        replace(spec, failures_in_a_row=0)
    with pytest.raises(MootSpecError, match=CHARACTERS):
        replace(spec, cut_actions_at=0)


def test_the_fields_keep_their_places() -> None:
    parts, stop = (Participant(Path("a.yaml")),), Stop(turns=3)
    spec = MootSpec("m", "Begin.", parts, stop, "host", "round-robin", 0.0, "continue", Path("m"))
    assert spec.path == Path("m")


def test_read_moot_resolves_paths_and_names_the_file(hello: Path, tmp_path: Path) -> None:
    spec = read_moot(hello)
    assert spec.name == "hello"
    assert all(p.agent.is_absolute() and p.agent.exists() for p in spec.participants)
    bad = tmp_path / "moot.yaml"
    bad.write_text("name: [\n", encoding="utf-8")
    with pytest.raises(MootSpecError, match="isn't valid YAML"):
        read_moot(bad)
    bad.write_text("name: m\n", encoding="utf-8")
    with pytest.raises(MootSpecError, match=r"moot\.yaml: 'participants'"):
        read_moot(bad)
    with pytest.raises(MootSpecError, match="can't read"):
        read_moot(tmp_path / "missing.yaml")


def test_the_three_voices_example_reads() -> None:
    from agent_commons import read_spec

    moot = read_moot(EXAMPLES / "three-voices" / "moot.yaml")
    assert moot.stop.turns == 10
    backends = [read_spec(p.agent).backend for p in moot.participants]
    assert backends == ["claude", "claude", "pod"]


def test_the_records_example_grants_its_researcher_a_pod() -> None:
    from agent_commons import read_spec
    from agent_commons.plugins.claude_code import settings_for

    moot = read_moot(EXAMPLES / "the-records" / "moot.yaml")
    researcher, skeptic = moot.participants
    assert skeptic.tools == ()
    [pod] = researcher.tools
    assert pod.settings["args"] == [str(EXAMPLES.parents[1] / "my-pod")]  # beside the repo
    settings = settings_for(read_spec(researcher.agent), researcher.tools)
    assert settings.allowed_mcp == ("mcp__records__ask",)


def test_relative_paths_in_granted_tools_are_the_moots(tmp_path: Path) -> None:
    folder = tmp_path / "moots"
    folder.mkdir()
    moot = folder / "moot.yaml"
    moot.write_text(
        "name: m\nopening: x\nstop: {turns: 1}\nparticipants:\n"
        "  - agent: agents/a.yaml\n"
        "    tools:\n"
        "      - MCP: {id: s, command: ./bin/server, args: [../pods/shop, --flag, plain/path]}\n"
        "      - MCP: {id: h, url: 'https://h.invalid/mcp'}\n"
        "      - MCP: {id: p, command: pod-server}\n",
        encoding="utf-8",
    )
    stdio, http, plain = read_moot(moot).participants[0].tools
    assert stdio.settings["command"] == str(folder / "bin" / "server")
    assert stdio.settings["args"] == [str(tmp_path / "pods" / "shop"), "--flag", "plain/path"]
    assert stdio.settings["id"] == "s"
    assert dict(http.settings) == {"id": "h", "url": "https://h.invalid/mcp"}
    assert plain.settings["command"] == "pod-server"  # found on the PATH, as written


def test_granted_tools_with_no_moot_file_stay_as_written() -> None:
    data = {
        **MINIMAL,
        "participants": [
            {"agent": "a.yaml", "tools": [{"MCP": {"id": "s", "command": "./server"}}]}
        ],
    }
    assert parse_moot(data).participants[0].tools[0].settings["command"] == "./server"


def test_the_with_you_example_seats_a_person_beside_two_agents() -> None:
    from agent_commons import read_spec

    moot = read_moot(EXAMPLES / "with-you" / "moot.yaml")
    specs = [read_spec(p.agent) for p in moot.participants]
    assert [s.backend for s in specs] == ["claude", "claude", "human"]
    assert moot.on_error == "continue"
    assert specs[2].options["wait"] > 0
    text = (EXAMPLES / "with-you" / "moot.yaml").read_text(encoding="utf-8")
    header = " ".join(line.lstrip("# ") for line in text.splitlines() if line.startswith("#"))
    assert "On Windows, take the wait out" in header  # select can't watch its console
