# Changelog

Every release, newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/). The release workflow publishes a version's section as
its GitHub release notes.

## [Unreleased]

### Added

- An example moot, `three-voices`: two agents on headless Claude Code and one context pod, ten turns
- The render names each turn's model

### Changed

- agentcommons is pinned at the commit with its `claude` and `pod` backends, with the `pod` extra
- `check` runs each participant's backend check, so a pod that isn't there, a Claude Code that can't
  be found or a missing extra is reported before a run

## [0.0.1] - 2026-12-12

The first version, as the repo started.

### Added

- The moot spec: participants (agent-commons specs with a name and tools each), the host and the
  opening, round-robin order, the pace, the stop rule (a turn limit and a phrase) and `on_error`
- The scheduler: every participant in turn with the whole conversation so far, the pace between
  turns, a failed turn recorded and the moot stopped or continued
- The transcript: one JSON line a turn with the text, actions, model, tokens and OpenTelemetry
  trace fields, and a Markdown render
- The `agent-entmoot` command: `check`, `run` and `render`
- An example moot of three scripted agents that runs offline
- The tooling: uv, ruff, mypy strict, pytest with the network blocked, pre-commit with gitleaks,
  CI on every pull request, Dependabot, and a tag-driven release through trusted publishing

[Unreleased]: https://github.com/jrkosinski/agent-entmoot/compare/v0.0.1...HEAD
[0.0.1]: https://github.com/jrkosinski/agent-entmoot/releases/tag/v0.0.1
