## What and Why

<!-- What the change does, and what it's for. Link the issue it settles. -->

## How It Was Tested

<!-- The tests added or changed, and anything run by hand. -->

## Checklist

- [ ] No test calls a model: a test that needs a backend uses a fake
- [ ] Any `@pytest.mark.enable_socket` marker has its reason here
- [ ] A change a user would notice has a line under `## [Unreleased]` in `CHANGELOG.md`
- [ ] A new turn order or stop rule has its key in the moot spec, a line in the spec module's
      docstring and a test that runs it on scripted agents

## Decided and Left Open

<!-- What the change decided, and what it leaves open. The maintainer writes the decision records
and UNKNOWNS.md entries from this. -->
