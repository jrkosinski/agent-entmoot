# 0004: A Pod's Server Starts With Its Turn, Not With the Moot

Decided 2026-12-12.

## Decision

The moot doesn't start or stop pod servers. A pod participant is an agent on agent-commons' `pod`
backend, which starts the pod's server over stdio for each turn and stops it after, or connects to
one already running at a URL. The scheduler stays the same loop for every backend.

## Why

- The design had the scheduler start pods through context-pods' `running.py` before the first
  turn, as `exercise.py` does. The `pod` backend reaches pods over MCP with no context-pods code,
  so doing that here would bring context-pods back in as a dependency of this package
- A server per turn costs about a second, against several for a pod's answer. Ten turns of the
  first live moot took under a minute in all
- A moot that wants its pods kept up can name a running server's URL in the pod's spec

## Consequences

- Each pod turn pays its server's start-up
- Nothing the moot starts can be left running when it ends
