# Security

## Reporting a Vulnerability

Report it privately: the repository's Security tab has a "Report a vulnerability" button, which
opens an advisory only you and the maintainer can see. Don't open an issue or a pull request for it. Say
what's affected, how to reproduce it and what it lets someone do.

## What Counts

The moot runs agents with whatever their specs and the moot file grant them (a participant's
`tools` in the moot file grant more than its spec), and what an agent does with a grant is the
business of whoever granted it. A vulnerability is anything that lets someone do more than that,
for example:

- An agent reaching files or tools that neither its spec nor the moot file grants
- The bench (`council ui`) taking a call without its token, from a Host other than 127.0.0.1 or
  localhost, or from anywhere but the machine it runs on
- The moot itself writing a key from the environment into a transcript, a trace or the shared
  folder, where no agent's action put it
- A moot file or a transcript that does something when it's only read

## Fixes

A fix goes into the next release; earlier versions don't get one.

## Keys

Keys belong in the environment, never in a moot or an agent spec. `CONTRIBUTING.md` says what to do
when one reaches a commit.
