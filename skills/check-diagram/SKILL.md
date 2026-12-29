---
name: check-diagram
description: Compares an Excalidraw drawing with the notes that it links and lists where the two no longer say the same thing (names changed, elements gone or never drawn, arrows that disagree with the text, broken links), for one drawing or a folder. Use it to check whether a diagram is still up to date with its notes, and after notes changed, started on those notes, to see whether a drawing that links them became old. It changes nothing.
---

# Does the diagram still say what its notes say?

Diagrams grow old in silence, and people decide by looking at them. The result is a report in your reply: each
difference with the sentence of the note and the point of the drawing.

**Change nothing.** Write neither notes nor drawings, also when the fix looks obvious: either side may be the right one,
and only the user knows which. A correction is a new request (the skill `excalidraw` draws).

## Requirements
- Python 3.11 or later, no package to install.
- A configuration file of the vault, given with `--config <file>` or found as the server finds it.
- The script is `scripts/check_diagram.py` in the folder of this file (`${CLAUDE_SKILL_DIR}`, here `<folder>`). It
  reads files and writes nothing, and it does not need Obsidian. Below, `<check>` stands for
  `python <folder>/scripts/check_diagram.py --config <file>` (without `--config` when the server's own is found).
- Read the notes with the server's `read_note`, each one whole: a long one in pieces (`max_chars` about 15000, then
  `start` = `next_start` until there is none). Without the server, read the files under the `vault:` that the script
  prints, and only those whose path it printed: the other folders are not yours.

## Which drawings
- **Started on notes** (they changed, or the user asks which drawings they made old): `<check> find <note>...`.
  If it says that no drawing links them, reply that in one line and stop: read nothing else. Else check each drawing
  that it lists against the given notes. Report the differences that concern those notes, and the broken links; read
  the other linked notes only to settle a doubt.
- **One drawing:** `<check> extract <drawing> [--note <note>]...`.
- **A folder:** `<check> list <folder>` first. Then `extract` each drawing that links a note or for which the
  user named one. With many drawings, give one drawing to each subagent if you can start them, with these rules.

Compare a drawing only with the notes that it links and the ones that the user names. When it links none, do not go
looking for notes: list it as not compared, and if one note is clearly its subject, offer it by name.

## What `extract` gives
- `things`: texts, shapes and icons with an id (`E7`), their position, what holds them, their colours.
- `arrows and lines`: whom each one joins; `->` has a head at the second end, an arrow head unless `triangle`,
  `diamond` or `bar` is named; `--` has none. A `sample of a legend` says what a kind of stroke means.
- `branches read together`: a trunk with its branches, or a path that runs into another, as one relation.
- `links`, each with the file that it means, or why it is broken.
- `near, not attached`, `text beside it (guess)`, names taken from `the text next to it` and the reading of branches
  come from geometry and may be wrong. Before a difference rests on one of them, look at the picture:
  `python <folder>/../excalidraw/scripts/excalidraw.py render <drawing> --png <temporary file>`, with
  `--crop x,y,w,h` for a part. It needs Obsidian, and the file goes outside the notes. Without the picture, say that
  the difference is not verified.
- `names of the drawing that these notes do not write`: where to look for a changed name. Most are paraphrases; none is
  a difference by itself.

## Compare
Read the convention of the drawing first (title, subtitle, legend, colours, symbols, dashes): an arrow means what the
drawing says it means. A free sketch with few words gives little to compare: say so.

Then read in both directions: for each thing and arrow that states something, the sentence of a note that speaks of it;
for each part of the notes on the subject of the drawing, whether the drawing lacks something that it needs.

A difference is:
- **broken link** (certain, the script finds it): no such file, heading or block;
- **name changed:** the notes call otherwise what has the same role and the same relations;
- **gone:** a note says that what is drawn was removed, replaced, merged or is no longer so, or gives the whole list
  and it is not there;
- **never drawn:** a note puts it beside things that are drawn (one more member of a set that the drawing shows as
  whole), or it changes what the drawing wants to say;
- **arrow or text that says otherwise:** direction, end, label, condition, order, number or kind of relation.

A difference is not:
- a paraphrase, synonym, translation, abbreviation or simplification;
- a word of the drawing that can be read so as to agree with the note, when the rest of the same phrase agrees: «planned,
  not done» against «will be done only if the work starts again» is no difference;
- something outside what the drawing is about: for a process, what happens before its first step or after its last one,
  and what acts on another thing than the one it follows. A thing that a way drawn already covers (a particular kind of
  it) is not one more way;
- a detail left out: a drawing is a selection. What it declares to leave out («main links only», «not drawn») is left
  out on purpose;
- something drawn that the notes say nothing about: they may just not treat it. Name these in one line as not checked;
- a plan, an idea or a past state of a note set against a drawing of the present one, or the reverse.

When two notes disagree with each other, report that, with both sentences. A sentence that only lists or describes the
drawing («the map of the four ways») is no evidence for what it shows.

## Check each difference before you report it
- Quote the sentence word for word, copied from the note you read, with the note and its heading. A difference that you
  cannot tie to a sentence is not reported (a broken link needs none).
- Try to disprove it: search every linked and named note for the name and its synonyms, and for a sentence that agrees
  with the drawing. If one does, drop the difference, or report that the notes disagree.
- What stands only on one reading of an ambiguous sentence or of an ambiguous word of the drawing goes apart, under
  «worth a look», or is dropped. When a note agrees with a part of a drawn phrase only, say which part differs.

## Report
Write in the language that the script gives in `reply in:`.

- For a folder, or several drawings, first the summary: drawings looked at, compared, with differences, not compared, broken links. Then the
  drawings with differences.
- In each drawing the certain differences (broken links) come before the judged ones, the stronger first.
- For each difference: its kind; the point of the drawing, as written there, with its position (for an arrow, both
  ends); what the drawing says; «the sentence», note and heading. Do not say which side to change.
- Close with the limits, in one or two lines: a broken link is certain, the rest is your judgment and may miss things or
  raise false alarms; and what was not compared (drawings without notes, images, freehand strokes, things that the
  notes do not treat).
- With nothing found, write «no difference found», not that the drawing is up to date. When you were started on notes,
  one line is enough.
