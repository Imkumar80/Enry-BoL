# How AI agents built the billing system

The code on this branch was written by two AI coding agents, Codex and Claude,
coordinated by [Agent Orchestrator](https://github.com/Imkumar80/agent-orchestrator-).
It split the larger goal into tasks, ran the agents side by side in separate
Git worktrees, tested every result, and combined the results.

## The problem

Voice billing crashed: `agent/tools.py` called three cart functions that did not
exist in `db.py`. Invoices could also sell more stock than there was.

## Who did what

| Goal | Task | Agent |
| --- | --- | --- |
| 1 | Reject voice messages that are not JSON objects | Codex |
| 2 | Refuse invoices with bad quantities or too little stock | Codex |
| 2 | Fix wrong intents in the offline parser | Claude |
| 3 | Saved carts, invoices and reports in `db.py` | Codex |
| 3 | Voice tools for the bill and low stock | Codex |
| 3 | REST API | Claude |
| 3 | README and CI | Claude |
| 3, after review | Stop two checkouts from selling the same stock | Codex |
| 3, after review | Fix the CI test command | Claude |

```mermaid
flowchart LR
    G[Goal 3] --> P[Codex proposes a plan] --> A{Approved?}
    A --> DB[Database<br/>Codex]
    A --> D[Docs and CI<br/>Claude]
    DB --> V[Voice tools<br/>Codex]
    DB --> R[REST API<br/>Claude]
    V --> T[Combined and tested]
    R --> T
    D --> T
    T --> C{Review}
    C -->|two bugs found| F[Two fixes<br/>Codex and Claude]
    F --> T2[Tested again and accepted]
```

Each task is its own commit, with the agent as the author and the task name in
the message: `git log --no-merges`.

## Results

| | Before | After |
| --- | --- | --- |
| Tests in the project | 4 | 82, all passing |
| Separate checks the agents never saw | 15 of 52 pass | 52 of 52 pass |

The three goals took about 14 minutes of working time and 3.7 million tokens, of
which 3.2 million were cached input. No task needed an automatic retry.

## What the agents got wrong

The first version of goal 3 passed all of the agents' own tests, but a review
found two bugs:

1. Two checkouts at the same moment could both sell the same stock.
2. The new CI command could not import the project.

Both went back to the agents as a change request, and they fixed them. Passing
tests are not a substitute for review.

## What people and other tools did

The project owner chose the project and asked for the work. Claude Code, used as
an assistant, wrote the goals, the plan for goal 2 and the separate checks,
approved the plans and did the review. The agents wrote the code and the tests.
This page was written afterwards by Claude Code; it is not agent output.

This was one run on a small project. It does not show that several agents do
better than one, and the voice features were not tried with a real microphone.
