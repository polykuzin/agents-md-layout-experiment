# <Module name> — agent instructions

<!-- Put this file at the module root. Next to it: CLAUDE.md containing the single line `@AGENTS.md`, so Claude Code
     loads it when the agent reads a file in this directory, and Codex / Cursor read AGENTS.md directly.
     Aim for 1–4 KB. Only what an agent cannot see from the code in five minutes. -->

<One or two sentences: what this module is responsible for, and what it is not.>

## Boundaries

- Depends on: `<module>`, `<module>` (and why, if not obvious).
- Must not depend on: `<module>` — <the rule and the test that enforces it>.
- Public surface: `<Type>`, `<function>` — everything else is internal.

## Invariants

- <A rule the code relies on that a reasonable change could break, and where it is checked.>
- <A contract shared with another platform or service, and the file that holds the other side.>

## How to test

```sh
<the exact command that runs this module's tests>
```

- <Fixtures, snapshot baselines, or test data that must be regenerated rather than edited, and how.>

## Pitfalls

- <A mistake that has actually happened here, in one line, with the symptom it produced.>
