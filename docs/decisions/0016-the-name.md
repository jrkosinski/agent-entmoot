# 0016: The Name

Decided 2026-12-25.

## Decision

The project is `council-of-the-wise`: the package on PyPI, the repository, and the module as
`council_of_the_wise`. The command is `council`. A conversation stays a moot, its spec `moot.yaml`,
and `council run`, `council render` and `council ui` keep their verbs. Until 25 December 2026 it
was `agent-entmoot`, with the module `agent_entmoot` and the command `agent-entmoot`.

## Why

- John, 25 December: the rename comes before the first release, because a PyPI name is permanent
  and a repository rename redirects while a package rename doesn't
- The name is Tolkien's own for the White Council, which keeps the allusion without a proper noun
  that a licensee might contest, as `council-of-elrond` would. `the-wise-council` read like a firm
- The command is `council`, not the package name, because it's typed often and the package name is
  five words. `council` is a package on PyPI as well, which doesn't block an import or a command of
  that name

## Consequences

- Nothing published carries the old name: 0.0.1 was never tagged
- The old repository URL redirects to the new one on GitHub; clones keep working, and a remote is
  updated with `git remote set-url`
- The service name in the trace and the bench's token header follow the new name
- The transcripts and moot files of earlier conversations name the format, not the package, and
  stay as they are
