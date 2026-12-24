Run one step of an Anvil memo thread in this folder. This session does exactly one thing.

1. Read `.anvil/skills/memo/SKILL.md` and `.anvil/skills/memo/commands/{{command}}.md`.
2. Carry out that command for the thread `{{thread}}`, following the command file exactly as written, including every sub-step it lists.
3. When the command is complete, print the one-line report it specifies and stop.

Rules for this session:

- `BRIEF.md` and everything under `{{thread}}/refs/` are inputs. Do not create, edit or delete anything there.
- Run only the `{{command}}` command. Do not run another memo command, and do not review or revise the memo yourself.
- Do not use the web. The reference material in this folder is the evidence base.
- Do not ask for confirmation; nobody will answer. If the command leaves you a choice, make it and note it in your final report.
