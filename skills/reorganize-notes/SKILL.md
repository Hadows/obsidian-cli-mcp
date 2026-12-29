---
name: reorganize-notes
description: Moves many notes of an Obsidian vault to new folders or names through the running app, and proves by counting the links before and after that none was broken or now leads to another note of the same name. Use it to reorganise, tidy up, sort into folders or batch rename notes. It works from the user's list of moves, or proposes one and waits for a yes. It does not merge or delete notes, rewrite their text or change tags.
---

# Reorganise notes

A large move damages links without saying so. The script moves one file at a time, counts after each move and stops at
the first difference. Never move the files yourself, one by one or with file tools: the proof would be lost.

## Requirements
- Obsidian with the command line interface enabled and "Automatically update internal links" on.
- Python 3.11 or later, no package to install.
- A configuration file of the vault (see the README of the product), given with `--config <file>` or found as the
  server finds it.
- The script is `scripts/reorganize.py` in the folder of this file (`${CLAUDE_SKILL_DIR}`).

## The plan
`{"moves": [{"from": "Inbox/a.md", "to": "Cooking/a.md", "reason": "recipe"}]}`, saved as a temporary file outside the
notes. Every entry is one file with its full vault path on both sides; a new name in `to` renames it. For a folder, list
its files (`list` with `kind=files`), attachments included.

- **The user gave the moves**: follow them exactly. Add, drop or change none; a doubt is a question.
- **The user gave none**: propose.
  - List the folders and files, read the notes to be placed, and look at how the vault is already arranged.
  - Few folders, by subject. Follow what the vault already does: its folder names, their language, depth and case.
    Reuse a folder before making one. Leave alone what is already well placed.
  - Give each group one line of reason.

## Steps
1. `python <script> check <plan.json>`: nothing moves. It lists every reason to refuse the plan, or the moves, the
   count of the links concerned, what is broken already, what the move will not rewrite, and the approval code.
2. Show the user the whole list, from where to where, with those warnings, and wait for a yes. A yes covers that plan
   only: after any change run `check` again and ask again. If you cannot ask, stop here and return the plan and code.
3. `python <script> run <plan.json> --state <state.json> --approved <code>`. The state file is outside the notes (a
   temporary folder, or a folder of the vault whose name starts with a dot). Keep it: going back needs it.
   Each move takes a second or more: give a long plan a generous time limit or run it in the background. A run cut
   off half way goes on with `resume` or back with `back`, from the same state file.
4. Act on the exit code:
   - `0`: done.
   - `1`: refused, nothing moved by this call. Correct what it names; never work around a refusal.
   - `2`: stopped. The moves done stay. Show the problems and let the user choose; do not choose for them.
     - Go on: `resume --state <state.json>` after the cause is fixed, or with `--accept` to keep these problems as
       they are.
     - Go back: `back --state <state.json>`, the inverse moves, last first, then the same count.
   - `3`: Obsidian did not answer. Stop and report. Later, `status`, then `resume` or `back` with the same state.
5. Report: the moves (the script writes `<state.json>.report.md`), the count before and after, the problems, the paths
   still written as text, the source folders left empty (delete none unless asked) and the path of the state file.

## What the count covers
- Covered: wiki links and Markdown links, to notes, headings and blocks; embeds; links in properties; canvas cards and
  links in canvas texts; links in Excalidraw drawings; reference-style definitions.
- Obsidian rewrites all of them on a move except reference-style definitions (`[x]: path`): the count finds those.
- Not links, so neither rewritten nor counted: HTML `href`, `obsidian://` addresses, paths written as text or in code,
  queries. The script lists the text notes that still hold an old full path; a shorter spelling is not searched.
- Not looked at: settings of Obsidian and of plugins, files in hidden folders, notes in off-limits folders (a move
  that one of them links to is refused), and any other program that keeps a path of the vault.
- A heading or block that was already missing is not told: a move does not change the content of a note.
