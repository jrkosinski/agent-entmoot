"""The shared folder: one folder a moot's seats read and write in, kept apart from what they say."""

from __future__ import annotations

import http.client
import json
import os
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from agent_commons import Agent, AgentSpec, Capability, Message, Turn, agent_from, load

from council_of_the_wise import Record, Transcript, read_moot, run
from council_of_the_wise.moot import seats_for
from council_of_the_wise.shared import WRITE_FOLDERS, briefing, changes, files_in
from council_of_the_wise.spec import MootSpecError, parse_moot
from council_of_the_wise.transcript import render

# The moot file's `shared`


def _moot(folder: Path, more: str = "", names: Sequence[str] = ("ann", "bob")) -> Path:
    for name in names:
        (folder / f"{name}.yaml").write_text(
            f"name: {name}\nbackend: scripted\ninstructions: Talk.\n"
            f"options: {{lines: ['{name} one', '{name} two', '{name} three']}}\n",
            encoding="utf-8",
        )
    seated = "".join(f"  - agent: {name}.yaml\n" for name in names)
    moot = folder / "moot.yaml"
    moot.write_text(
        f"name: m\nopening: Go.\nparticipants:\n{seated}stop: {{turns: 4}}\n{more}",
        encoding="utf-8",
    )
    return moot


def test_the_shared_folder_is_beside_the_moot_file_when_left_out(tmp_path: Path) -> None:
    assert read_moot(_moot(tmp_path)).shared == tmp_path.resolve() / "shared"


def test_a_relative_shared_folder_is_read_from_the_moot_file(tmp_path: Path) -> None:
    spec = read_moot(_moot(tmp_path, "shared: ../board\n"))
    assert spec.shared == tmp_path.resolve().parent / "board"


def test_a_shared_folder_can_be_absolute_or_from_home(tmp_path: Path) -> None:
    assert read_moot(_moot(tmp_path, f"shared: {tmp_path / 'x'}\n")).shared == tmp_path / "x"
    home = read_moot(_moot(tmp_path, "shared: ~/board\n")).shared
    assert home == Path("~/board").expanduser().resolve()


@pytest.mark.parametrize("off", ["false", "null", "no"])
def test_false_or_null_means_no_shared_folder(tmp_path: Path, off: str) -> None:
    assert read_moot(_moot(tmp_path, f"shared: {off}\n")).shared is None


@pytest.mark.parametrize("bad", ["true", "3", "''", "[a]", "{a: 1}"])
def test_a_shared_that_is_not_a_folder_is_refused(tmp_path: Path, bad: str) -> None:
    with pytest.raises(MootSpecError, match="'shared'"):
        read_moot(_moot(tmp_path, f"shared: {bad}\n"))


def test_a_moot_built_without_a_file_has_no_shared_folder_unless_told() -> None:
    data = {"name": "m", "opening": "Go.", "participants": [{"agent": "/a.yaml"}]}
    assert parse_moot({**data, "stop": {"turns": 1}}).shared is None
    told = parse_moot({**data, "stop": {"turns": 1}, "shared": "/tmp/board"})
    assert told.shared == Path("/tmp/board").resolve()
    with pytest.raises(MootSpecError, match="relative"):
        parse_moot({**data, "stop": {"turns": 1}, "shared": "board"})


# The folder's files and what a turn changed


def test_files_in_a_folder_leave_out_hidden_ones_and_follow_no_links(tmp_path: Path) -> None:
    (tmp_path / "plan.md").write_text("a", encoding="utf-8")
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "b.md").write_text("bb", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("x", encoding="utf-8")
    (tmp_path / ".hidden.md").write_text("x", encoding="utf-8")
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    (outside / "secret.md").write_text("x", encoding="utf-8")
    (tmp_path / "away").symlink_to(outside)
    (tmp_path / "far.md").symlink_to(outside / "secret.md")
    assert sorted(files_in(tmp_path)) == ["notes/b.md", "plan.md"]
    assert files_in(tmp_path / "missing") == {}


def test_changes_say_what_was_added_changed_and_removed(tmp_path: Path) -> None:
    (tmp_path / "kept.md").write_text("same", encoding="utf-8")
    (tmp_path / "edited.md").write_text("one", encoding="utf-8")
    (tmp_path / "gone.md").write_text("x", encoding="utf-8")
    before = files_in(tmp_path)
    (tmp_path / "edited.md").write_text("two, longer", encoding="utf-8")
    (tmp_path / "gone.md").unlink()
    (tmp_path / "new.md").write_text("x", encoding="utf-8")
    assert changes(before, files_in(tmp_path)) == (
        {"file": "edited.md", "change": "changed"},
        {"file": "gone.md", "change": "removed"},
        {"file": "new.md", "change": "added"},
    )
    assert changes(before, before) == ()


def test_an_edit_that_keeps_the_size_is_still_a_change(tmp_path: Path) -> None:
    file = tmp_path / "plan.md"
    file.write_text("one", encoding="utf-8")
    before = files_in(tmp_path)
    file.write_text("two", encoding="utf-8")
    os.utime(file, ns=(before["plan.md"][0] + 1, before["plan.md"][0] + 1))
    assert changes(before, files_in(tmp_path)) == ({"file": "plan.md", "change": "changed"},)


def test_the_briefing_names_the_folder_and_who_last_changed_each_file(tmp_path: Path) -> None:
    (tmp_path / "plan.md").write_text("x", encoding="utf-8")
    (tmp_path / "mine.md").write_text("x", encoding="utf-8")
    said = briefing(tmp_path, {"plan.md": ("bob", 3)})
    assert str(tmp_path) in said
    assert "- plan.md, last changed by bob at turn 3" in said
    assert "- mine.md\n" in said + "\n"
    assert "which files you wrote" in said
    assert "It's empty so far." in briefing(tmp_path / "nothing", {})


def test_a_long_listing_is_cut_and_says_how_many_more(tmp_path: Path) -> None:
    for n in range(60):
        (tmp_path / f"f{n:02}.md").write_text("x", encoding="utf-8")
    said = briefing(tmp_path, {})
    assert "- f49.md" in said
    assert "- f50.md" not in said
    assert "and 10 more" in said


# The run


class Writing:
    """Writes `<name>.md` in the shared folder it was told of, then says so."""

    name = "writing"

    def __init__(self, seen: list[tuple[str, str]]) -> None:
        self.seen = seen

    def run(
        self, spec: AgentSpec, messages: Sequence[Message], tools: Sequence[Capability]
    ) -> Turn:
        """Note the instructions, and write in the folder they name, if any."""
        del messages, tools
        self.seen.append((spec.name, spec.instructions))
        for line in spec.instructions.splitlines():
            if line.startswith("The shared folder: "):
                folder = Path(line.removeprefix("The shared folder: "))
                if folder.is_dir():
                    page = folder / f"{spec.name}.md"
                    page.write_text(page.read_text() + "+" if page.exists() else "+")
        return Turn(text=f"{spec.name} wrote.")


def _writers(seen: list[tuple[str, str]]) -> Callable[[Path], Agent]:
    def loader(path: Path) -> Agent:
        return agent_from(load(path).spec, using=Writing(seen))

    return loader


def test_each_turn_is_briefed_on_the_folder_and_records_what_it_wrote(tmp_path: Path) -> None:
    spec = read_moot(_moot(tmp_path))
    assert spec.shared is not None
    spec.shared.mkdir()
    seen: list[tuple[str, str]] = []
    transcript = Transcript(tmp_path / "m.jsonl")
    run(spec, transcript, load=_writers(seen))
    records = list(transcript)
    assert [r.shared for r in records] == [
        ({"file": "ann.md", "change": "added"},),
        ({"file": "bob.md", "change": "added"},),
        ({"file": "ann.md", "change": "changed"},),
        ({"file": "bob.md", "change": "changed"},),
    ]
    assert seen[0][1].startswith("Talk.\n\n")
    assert "It's empty so far." in seen[0][1]
    assert "- ann.md, last changed by ann at turn 1" in seen[1][1]
    assert "- bob.md, last changed by bob at turn 2" in seen[3][1]


def test_who_changed_a_file_is_remembered_when_the_moot_goes_on(tmp_path: Path) -> None:
    spec = read_moot(_moot(tmp_path))
    assert spec.shared is not None
    spec.shared.mkdir()
    transcript = Transcript(tmp_path / "m.jsonl")
    run(spec, transcript, load=_writers([]), turns=2)
    seen: list[tuple[str, str]] = []
    run(spec, transcript, load=_writers(seen), turns=3)
    assert "- bob.md, last changed by bob at turn 2" in seen[0][1]


def test_a_failed_turn_still_records_what_it_wrote(tmp_path: Path) -> None:
    spec = read_moot(_moot(tmp_path, "on_error: continue\n"))
    assert spec.shared is not None
    spec.shared.mkdir()

    class Scribbling:
        name = "scribbling"

        def run(
            self, spec: AgentSpec, messages: Sequence[Message], tools: Sequence[Capability]
        ) -> Turn:
            del messages, tools
            (tmp_path / "shared" / f"{spec.name}.md").write_text("half", encoding="utf-8")
            raise RuntimeError("out of time")

    def loader(path: Path) -> Agent:
        return agent_from(load(path).spec, using=Scribbling())

    transcript = Transcript(tmp_path / "m.jsonl")
    run(spec, transcript, load=loader, turns=1)
    [record] = transcript
    assert not record.ok
    assert record.shared == ({"file": "ann.md", "change": "added"},)


def test_no_shared_folder_means_no_briefing_and_nothing_recorded(tmp_path: Path) -> None:
    spec = read_moot(_moot(tmp_path, "shared: false\n"))
    seen: list[tuple[str, str]] = []
    transcript = Transcript(tmp_path / "m.jsonl")
    run(spec, transcript, load=_writers(seen))
    assert all(instructions == "Talk." for _, instructions in seen)
    assert all(r.shared == () for r in transcript)
    assert not (tmp_path / "shared").exists()


def test_a_person_is_not_briefed(tmp_path: Path) -> None:
    moot = _moot(tmp_path)
    (tmp_path / "bob.yaml").write_text(
        "name: bob\nbackend: human\ninstructions: You sit in.\n", encoding="utf-8"
    )
    seen: list[tuple[str, str]] = []

    def loader(path: Path) -> Agent:
        return agent_from(load(path).spec, using=Writing(seen))

    run(read_moot(moot), Transcript(tmp_path / "m.jsonl"), load=loader, turns=2)
    assert seen[1] == ("bob", "You sit in.")


# A pod seat is given the folder to write in


def _pod_moot(folder: Path, env: str = "", more: str = "", pod: str = "pod: /pods/mine") -> Path:
    (folder / "pod.yaml").write_text(
        f"name: archivist\nbackend: pod\ninstructions: Look it up.\noptions:\n  {pod}\n{env}",
        encoding="utf-8",
    )
    (folder / "talk.yaml").write_text(
        "name: talker\nbackend: scripted\ninstructions: Talk.\noptions: {lines: [hi, hi]}\n",
        encoding="utf-8",
    )
    moot = folder / "moot.yaml"
    moot.write_text(
        "name: m\nopening: Go.\nparticipants:\n  - agent: pod.yaml\n  - agent: talk.yaml\n"
        f"stop: {{turns: 2}}\n{more}",
        encoding="utf-8",
    )
    return moot


def _specs(seen: list[AgentSpec]) -> Callable[[Path], Agent]:
    """Loads each spec as it is, on a backend that notes the spec it's run with."""

    class Noting:
        name = "noting"

        def run(
            self, spec: AgentSpec, messages: Sequence[Message], tools: Sequence[Capability]
        ) -> Turn:
            del messages, tools
            seen.append(spec)
            return Turn(text="noted")

    def loader(path: Path) -> Agent:
        return agent_from(load(path).spec, using=Noting())

    return loader


def test_a_pod_seat_may_write_in_the_shared_folder(tmp_path: Path) -> None:
    spec = read_moot(_pod_moot(tmp_path))
    pod, talker = seats_for(spec, _specs([]))
    assert pod.agent.spec.options["env"] == {WRITE_FOLDERS: str(tmp_path.resolve() / "shared")}
    assert "env" not in talker.agent.spec.options


def test_a_pod_seats_own_write_folders_are_kept(tmp_path: Path) -> None:
    env = "  env: {POD_WRITE_FOLDERS: /plans, POD_MODEL: haiku}\n"
    spec = read_moot(_pod_moot(tmp_path, env))
    pod, _ = seats_for(spec, _specs([]))
    shared = str(tmp_path.resolve() / "shared")
    assert pod.agent.spec.options["env"] == {
        WRITE_FOLDERS: os.pathsep.join(["/plans", shared]),
        "POD_MODEL": "haiku",
    }


def test_a_pod_seat_that_already_names_the_folder_is_left_as_it_is(tmp_path: Path) -> None:
    shared = str(tmp_path.resolve() / "shared")
    spec = read_moot(_pod_moot(tmp_path, f"  env: {{POD_WRITE_FOLDERS: {shared}}}\n"))
    pod, _ = seats_for(spec, _specs([]))
    assert pod.agent.spec.options["env"] == {WRITE_FOLDERS: shared}


def test_a_pod_reached_over_http_is_not_given_the_folder(tmp_path: Path) -> None:
    spec = read_moot(_pod_moot(tmp_path, pod="url: http://127.0.0.1:9/mcp"))
    pod, _ = seats_for(spec, _specs([]))
    assert "env" not in pod.agent.spec.options


def test_no_shared_folder_gives_a_pod_nothing(tmp_path: Path) -> None:
    pod, _ = seats_for(read_moot(_pod_moot(tmp_path, more="shared: false\n")), _specs([]))
    assert "env" not in pod.agent.spec.options


def test_the_folder_is_made_before_the_first_turn_when_a_pod_is_given_it(tmp_path: Path) -> None:
    made: list[bool] = []
    spec = read_moot(_pod_moot(tmp_path))
    seen: list[AgentSpec] = []
    loader = _specs(seen)

    def watching(path: Path) -> Agent:
        made.append((tmp_path / "shared").is_dir())
        return loader(path)

    run(spec, Transcript(tmp_path / "m.jsonl"), load=watching)
    assert (tmp_path / "shared").is_dir()
    assert made == [False, False]  # made after the seats are loaded and checked
    assert seen[0].options["env"][WRITE_FOLDERS] == str(tmp_path.resolve() / "shared")


def test_a_moot_with_no_pod_seat_leaves_a_missing_folder_unmade(tmp_path: Path) -> None:
    seen: list[tuple[str, str]] = []
    run(read_moot(_moot(tmp_path)), Transcript(tmp_path / "m.jsonl"), load=_writers(seen))
    assert not (tmp_path / "shared").exists()
    assert all(instructions == "Talk." for _, instructions in seen)  # nothing there to tell of


def test_a_folder_that_cannot_be_made_is_refused_before_any_turn(tmp_path: Path) -> None:
    (tmp_path / "shared").write_text("a file in the way", encoding="utf-8")
    transcript = Transcript(tmp_path / "m.jsonl")
    with pytest.raises(OSError, match="shared"):
        run(read_moot(_pod_moot(tmp_path)), transcript, load=_specs([]))
    assert list(transcript) == []


# The transcript


def test_a_record_keeps_its_changes_and_leaves_none_out() -> None:
    changed = Record(
        moot="m", turn=1, at="t", speaker="a", text="x",
        shared=({"file": "plan.md", "change": "added"},),
    )  # fmt: skip
    assert Record.from_json(changed.to_json()) == changed
    plain = Record(moot="m", turn=1, at="t", speaker="a", text="x")
    assert "shared" not in json.loads(plain.to_json())
    assert Record.from_json(plain.to_json()) == plain


def test_the_render_lists_the_files_a_turn_wrote() -> None:
    record = Record(
        moot="m", turn=1, at="t", speaker="a", text="Done.",
        shared=({"file": "plan.md", "change": "added"}, {"file": "old.md", "change": "removed"}),
    )  # fmt: skip
    text = render([record])
    assert "- Shared folder: `plan.md` added, `old.md` removed" in text


# The bench


@pytest.fixture
def board(tmp_path: Path) -> Path:
    """A moot whose shared folder holds two files and a link out."""
    moot = _moot(tmp_path)
    shared = tmp_path / "shared"
    (shared / "notes").mkdir(parents=True)
    (shared / "plan.md").write_text("# Plan\n\n```mermaid\ngraph TD; a-->b\n```\n", "utf-8")
    (shared / "notes" / "b.txt").write_text("bee", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("not yours", encoding="utf-8")
    (shared / "out.txt").symlink_to(tmp_path / "secret.txt")
    (shared / "blob.bin").write_bytes(b"\xff\xfe\x00\x01")
    return moot


@pytest.fixture
def served_bench() -> Iterator[tuple[object, str, object]]:
    from council_of_the_wise import ui

    bench = ui.Bench()
    server = ui.serve(bench, port=0)
    try:
        yield server, server.token, bench
    finally:
        server.close()
        bench.stop()
        bench.join(5)


def _get(server: object, path: str) -> tuple[int, dict[str, object]]:
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)  # type: ignore[attr-defined]
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        return response.status, json.loads(response.read() or b"{}")
    finally:
        connection.close()


@pytest.mark.enable_socket
def test_the_bench_lists_the_shared_folder_of_the_moot_shown(
    served_bench: tuple[object, str, object], board: Path
) -> None:
    server, token, bench = served_bench
    assert _get(server, f"/shared?token={token}")[0] == 404  # nothing shown yet
    assert bench.load(str(board)) is None  # type: ignore[attr-defined]
    status, listing = _get(server, f"/shared?token={token}")
    assert status == 200
    assert listing["folder"] == str(board.parent.resolve() / "shared")
    files: Any = listing["files"]
    assert [f["file"] for f in files] == ["blob.bin", "notes/b.txt", "plan.md"]


@pytest.mark.enable_socket
def test_the_bench_reads_a_shared_file(
    served_bench: tuple[object, str, object], board: Path
) -> None:
    server, token, bench = served_bench
    bench.load(str(board))  # type: ignore[attr-defined]
    status, read = _get(server, f"/shared?token={token}&file=notes/b.txt")
    assert (status, read) == (200, {"file": "notes/b.txt", "text": "bee"})


@pytest.mark.enable_socket
@pytest.mark.parametrize(
    ("file", "status"),
    [
        ("../secret.txt", 404),
        ("/etc/hostname", 404),
        ("out.txt", 404),
        ("notes", 404),
        ("missing.md", 404),
        ("blob.bin", 415),
    ],
)
def test_the_bench_reads_nothing_outside_the_folder_and_only_text(
    served_bench: tuple[object, str, object], board: Path, file: str, status: int
) -> None:
    server, token, bench = served_bench
    bench.load(str(board))  # type: ignore[attr-defined]
    assert _get(server, f"/shared?token={token}&file={file}")[0] == status


@pytest.mark.enable_socket
def test_the_bench_refuses_a_file_too_big_to_show(
    served_bench: tuple[object, str, object], board: Path
) -> None:
    from council_of_the_wise import ui

    server, token, bench = served_bench
    (board.parent / "shared" / "huge.md").write_text("x" * (ui.LARGEST_SHARED + 1), "utf-8")
    bench.load(str(board))  # type: ignore[attr-defined]
    assert _get(server, f"/shared?token={token}&file=huge.md")[0] == 413


@pytest.mark.enable_socket
def test_the_shared_folder_needs_the_token(
    served_bench: tuple[object, str, object], board: Path
) -> None:
    server, _, bench = served_bench
    bench.load(str(board))  # type: ignore[attr-defined]
    assert _get(server, "/shared?file=plan.md")[0] == 403


def test_the_page_loads_its_renderers_pinned_and_checked() -> None:
    from importlib import resources

    page = resources.files("council_of_the_wise").joinpath("ui.html").read_text(encoding="utf-8")
    for script in ("marked@15.0.12", "dompurify@3.2.6", "mermaid@11.6.0"):
        assert f"https://cdn.jsdelivr.net/npm/{script}/" in page
    assert page.count('integrity: "sha384-') == 3
    assert 'securityLevel: "strict"' in page
    assert "DOMPurify.sanitize(" in page


# From the review of PR #17


def test_a_file_that_goes_while_it_is_looked_at_is_left_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "kept.md").write_text("x", encoding="utf-8")
    (tmp_path / "4913").write_text("x", encoding="utf-8")  # an editor's probe, gone at once
    real = Path.stat

    def stat(self: Path, *args: object, **kwargs: object) -> os.stat_result:
        if self.name == "4913":
            raise FileNotFoundError(self)
        return real(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "stat", stat)
    assert list(files_in(tmp_path)) == ["kept.md"]


def test_a_folder_that_cannot_be_read_has_no_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def walk(top: object) -> Iterator[tuple[str, list[str], list[str]]]:
        raise PermissionError(f"no: {top}")

    monkeypatch.setattr(os, "walk", walk)
    assert files_in(tmp_path) == {}


def test_a_turn_is_written_when_its_folder_cannot_be_looked_at(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = read_moot(_moot(tmp_path))
    assert spec.shared is not None
    spec.shared.mkdir()
    real = Path.is_symlink

    def is_symlink(self: Path) -> bool:  # only the look at the folder asks this
        if self.name.endswith(".md") and self.parent.name == "shared":
            raise PermissionError(self)
        return real(self)

    monkeypatch.setattr(Path, "is_symlink", is_symlink)
    transcript = Transcript(tmp_path / "m.jsonl")
    run(spec, transcript, load=_writers([]), turns=2)
    assert [r.text for r in transcript] == ["ann wrote.", "bob wrote."]


@pytest.mark.parametrize("env", ["5", "[[POD_MODEL, haiku]]", "hello"])
def test_a_pod_seats_env_that_is_not_a_mapping_is_left_for_the_backend(
    tmp_path: Path, env: str
) -> None:
    spec = read_moot(_pod_moot(tmp_path, f"  env: {env}\n"))
    pod, _ = seats_for(spec, _specs([]))
    assert not isinstance(pod.agent.spec.options["env"], dict)  # as written, for pod's refusal


def test_a_seat_whose_env_is_not_a_mapping_does_not_stop_the_run(tmp_path: Path) -> None:
    moot = _moot(tmp_path)
    (tmp_path / "bob.yaml").write_text(
        "name: bob\nbackend: scripted\ninstructions: Talk.\n"
        "options: {lines: [hi, hi], env: [[A, b]]}\n",
        encoding="utf-8",
    )
    transcript = Transcript(tmp_path / "m.jsonl")
    run(read_moot(moot), transcript, load=_writers([]), turns=2)
    assert len(list(transcript)) == 2


@pytest.mark.enable_socket
def test_a_shared_file_that_goes_before_it_is_read_is_not_found(
    served_bench: tuple[object, str, object], board: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    server, token, bench = served_bench
    bench.load(str(board))  # type: ignore[attr-defined]
    real = Path.read_bytes

    def read_bytes(self: Path) -> bytes:
        if self.name == "plan.md":
            raise FileNotFoundError(self)
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    assert _get(server, f"/shared?token={token}&file=plan.md")[0] == 404


def test_the_page_keeps_a_diagrams_source_and_fetches_no_outside_images() -> None:
    from importlib import resources

    page = resources.files("council_of_the_wise").joinpath("ui.html").read_text(encoding="utf-8")
    assert "dataset.source" in page  # a diagram that fails shows its source, not its labels
    assert (
        '<meta http-equiv="Content-Security-Policy" content="img-src \'self\' data: blob:">' in page
    )
