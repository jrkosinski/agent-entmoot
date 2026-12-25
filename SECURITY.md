# Security

## Reporting a Vulnerability

Report it privately: the repository's Security tab has a "Report a vulnerability" button, which
opens an advisory only the maintainer can see. Don't open an issue or a pull request for it. Say
what's affected, how to reproduce it and what it lets someone do.

## What Counts

The moot runs agents with whatever its agent specs grant them, and what an agent does with a grant
is the spec's business. A vulnerability is the moot doing more than that, for example:

- An agent reaching files or tools its spec doesn't grant, through the moot
- The bench (`council ui`) taking a call without its token, from a Host other than 127.0.0.1 or
  localhost, or from anywhere but the machine it runs on
- A key from the environment written into a transcript, a trace or the shared folder

## Fixes

A fix goes into the next release; earlier versions don't get one.

## Keys

Keys belong in the environment, never in a moot or an agent spec. `CONTRIBUTING.md` says what to do
when one reaches a commit.
