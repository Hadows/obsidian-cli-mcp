#!/usr/bin/env python3
"""Move many files of an Obsidian vault and prove, by counting the links before and after, that none was damaged.

    reorganize.py check  <plan.json>                            validate the plan, count, print the approval code
    reorganize.py run    <plan.json> --state S --approved CODE  move, one at a time, checking after each move
    reorganize.py resume --state S [--accept]                   go on after a stop
    reorganize.py back   --state S                              inverse moves, last one first, then the count
    reorganize.py status --state S                              where the run is

A plan is {"moves": [{"from": "old/path.md", "to": "new/path.md", "reason": "optional"}]}.
S is a JSON file outside the notes; the report is written beside it (S.report.md).
--config <file> gives the configuration of the vault (else the server's own lookup).
Exit code: 0 done, 1 refused (nothing was moved by this call), 2 stopped on a problem (ask the user),
3 Obsidian did not answer (stop and report).
"""

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "server"))
from obsidian_cli_mcp.core import AppError, CoreError, Vault  # noqa: E402
from obsidian_cli_mcp.core.paths import exact, fold  # noqa: E402

VERSION = 1
# Seconds: the app rewrites links and indexes them shortly after a move.
STEP = 0.5
SETTLED_BAD = 5.0   # an unexpected count that stays the same this long is real
DEADLINE = 30.0
OK, REFUSED, STOPPED, NO_APP = 0, 1, 2, 3


class Refused(Exception):
    """The request cannot be carried out; nothing was moved by this call."""


# ---------------------------------------------------------------------- plan

def load_plan(file) -> list:
    try:
        data = json.loads(Path(file).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        raise Refused(f"Cannot read the plan {file}: {error}") from None
    moves = data.get("moves") if isinstance(data, dict) else None
    if not isinstance(moves, list) or not moves:
        raise Refused('A plan is {"moves": [{"from": "...", "to": "..."}]} with at least one move.')
    for number, move in enumerate(moves, 1):
        if (not isinstance(move, dict) or set(move) - {"from", "to", "reason"}
                or not all(isinstance(move.get(k), str) and move.get(k).strip() for k in ("from", "to"))):
            raise Refused(f"Move {number}: it takes 'from', 'to' and optionally 'reason', as strings.")
    return moves


def digest(moves) -> str:
    """The approval code: it changes with any source, destination or order."""
    text = json.dumps([[m["from"], m["to"]] for m in moves], ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def validate(vault, moves) -> list:
    """Return the moves with clean paths, or raise with every problem found. Nothing is moved."""
    errors, clean = [], []
    for number, move in enumerate(moves, 1):
        try:
            clean.append({"from": vault.policy.check(move["from"]), "to": vault.policy.check(move["to"]),
                          "reason": str(move.get("reason") or "")})
        except CoreError as error:
            errors.append(f"Move {number} ({move['from']} -> {move['to']}): {error}")
    if errors:
        raise Refused("\n".join(errors))

    files = {fold(p): p for p in vault.files()}
    folders = {fold(p): p for p in vault.folders()}
    sources = {fold(m["from"]) for m in clean}
    seen_from, seen_to = set(), set()
    for number, move in enumerate(clean, 1):
        old, new = move["from"], move["to"]
        label = f"Move {number} ({old} -> {new})"
        here = []
        if old == new:
            here.append("source and destination are the same")
        if os.path.splitext(old)[1].lower() != os.path.splitext(new)[1].lower():
            here.append("the destination is a full path with the same extension as the source")
        if fold(old) in seen_from:
            here.append("this source is already in the plan")
        if fold(new) in seen_to:
            here.append("two files would go to the same path")
        seen_from.add(fold(old))
        seen_to.add(fold(new))
        kind = vault.kind(old)
        if kind == "folder":
            here.append("the source is a folder: give its files one by one")
        elif kind is None:
            here.append("the source does not exist (give the exact path)")
        case_only = exact(old) == exact(new)
        if not case_only and old != new:
            if fold(new) in sources:
                here.append("the destination is the source of another move: chains and swaps are refused")
            elif fold(new) in files or vault.kind(new) is not None:
                here.append(f"the destination already exists: {files.get(fold(new), new)}")
            elif fold(new) in folders:
                here.append("the destination is a folder")
        parts = new.split("/")
        for depth in range(1, len(parts)):
            above = "/".join(parts[:depth])
            if fold(above) in files:
                here.append(f"a file stands where a folder of the destination is needed: {files[fold(above)]}")
        if kind == "file":
            try:
                vault.check_move(old)
            except AppError:
                raise
            except CoreError as error:
                here.append(str(error))
        errors.extend(f"{label}: {text}" for text in here)
    if errors:
        raise Refused("\n".join(errors))
    return clean


# --------------------------------------------------------------------- count

def scope(moves) -> tuple:
    """What the link map is asked about: every old and new path, and every old and new file name."""
    paths = sorted({p for m in moves for p in (m["from"], m["to"])})
    names = set()
    for path in paths:
        name = path.rsplit("/", 1)[-1]
        names.add(name)
        names.add(os.path.splitext(name)[0])
    return paths, sorted(names)


def count(links) -> dict:
    working = sum(1 for row in links if row["target"] is not None)
    return {"working": working, "broken": len(links) - working}


def grouped(links, moved=None) -> dict:
    """References by (note, place), in order. `moved` maps a present path to the path to file it under."""
    moved = moved or {}
    places = {}
    for row in links:
        places.setdefault((moved.get(row["source"], row["source"]), row["group"]), []).append(row)
    return places


def compare(before, after, done) -> list:
    """What differs from a move that damages nothing: every reference of `before` still leads to the same file,
    wherever `done` put it, and what led nowhere still does. Problems are told in the paths of `before`."""
    forward = {m["from"]: m["to"] for m in done}
    back = {m["to"]: m["from"] for m in done}
    old_places, new_places = grouped(before), grouped(after, back)
    problems = []
    for place in sorted(set(old_places) | set(new_places)):
        note, group = place
        was, now = old_places.get(place, []), new_places.get(place, [])
        if len(was) != len(now):
            problems.append({"kind": "changed", "note": note, "group": group, "index": None,
                             "expected": len(was), "found": len(now), "link": None})
            continue
        for index, (old, new) in enumerate(zip(was, now)):
            expected = None if old["target"] is None else forward.get(old["target"], old["target"])
            if new["target"] == expected and new["sub"] == old["sub"]:
                continue
            kind = ("broken" if new["target"] is None and expected is not None else
                    "revived" if expected is None and new["target"] is not None else
                    "redirected" if new["target"] != expected else "changed")
            problems.append({"kind": kind, "note": note, "group": group, "index": index,
                             "expected": expected, "found": new["target"], "link": new["link"]})
    return problems


def rewritten(before, after, done) -> int:
    back = {m["to"]: m["from"] for m in done}
    old_places, new_places = grouped(before), grouped(after, back)
    return sum(1 for place, was in old_places.items()
               for old, new in zip(was, new_places.get(place, [])) if old["link"] != new["link"])


def problem_key(problem) -> list:
    return [problem["note"], problem["group"], problem["index"], problem["kind"]]


def describe(problem) -> str:
    where = f"{problem['note']} ({problem['group']})"
    link = f" [{problem['link']}]" if problem.get("link") else ""
    kind = problem["kind"]
    if kind == "broken":
        return f"BROKEN  {where}{link}: it led to {problem['expected']}, now it leads nowhere"
    if kind == "redirected":
        return (f"OTHER NOTE  {where}{link}: it should lead to {problem['expected']}, "
                f"it leads to {problem['found']}")
    if kind == "revived":
        return f"WAS BROKEN  {where}{link}: it led nowhere, now it leads to {problem['found']}"
    if kind == "unread":
        return f"NOT COUNTED  {problem['note']}: the app has not indexed it, so its links are not proved"
    if kind == "changed" and problem["index"] is None:
        return f"CHANGED  {where}: {problem['expected']} references before, {problem['found']} now"
    return f"CHANGED  {where}{link}: the heading or block of the link is different"


# ----------------------------------------------------------------------- run

class Run:
    def __init__(self, vault, state_file=None, clock=time.monotonic, sleep=time.sleep, out=print):
        self.vault = vault
        self.clock = clock
        self.sleep = sleep
        self.out = out
        self.state = None
        self.file = None
        if state_file is None:  # check writes nothing
            return
        self.file = Path(state_file).resolve()
        inside = os.path.relpath(self.file, vault.root) if _under(self.file, vault.root) else None
        if self.file.suffix.lower() != ".json" or (
                inside is not None and not any(part.startswith(".") for part in Path(inside).parts[:-1])):
            raise Refused("The state file is a .json file outside the notes: outside the vault, "
                          "or in a folder of it whose name starts with a dot.")

    # -- state --------------------------------------------------------------

    def save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.file.with_name(self.file.name + ".tmp")
        temporary.write_text(json.dumps(self.state, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporary, self.file)

    def load(self) -> None:
        try:
            self.state = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise Refused(f"Cannot read the state file {self.file}: {error}") from None
        if self.state.get("version") != VERSION:
            raise Refused("This state file was written by another version of the script.")
        if os.path.normcase(self.state["vault"]) != os.path.normcase(self.vault.root):
            raise Refused("This state file belongs to another vault than the configured one.")

    @property
    def moves(self) -> list:
        return self.state["moves"]

    def done_moves(self) -> list:
        return [self.moves[i] for i in self.state["done"]]

    # -- reading ------------------------------------------------------------

    def settle(self, judge) -> tuple:
        """Read the link map until it stops changing. Returns (map, problems): at once when two readings agree
        that all is as expected, after a while when they agree that it is not."""
        paths, names = scope(self.moves if self.state else self._planned)
        start = self.clock()
        previous, since = None, start
        while True:
            found = self.vault.link_map(paths, names)
            problems = judge(found)
            now = self.clock()
            same = previous is not None and found == previous
            if not same:
                since = now
            elif not problems or now - since >= SETTLED_BAD:
                return found, problems
            if now - start >= DEADLINE:
                return found, problems
            previous = found
            self.sleep(STEP)

    def check_done(self, ignore_accepted=True) -> tuple:
        """The count of now against the one of the beginning."""
        done = self.done_moves()
        known_stale = set(self.state["stale"])
        forward = {m["from"]: m["to"] for m in done}
        accepted = self.state["accepted"] if ignore_accepted else []

        def judge(found):
            problems = compare(self.state["before"], found["links"], done)
            problems = [p for p in problems if problem_key(p) not in accepted]
            for path in found["stale"]:
                if path not in {forward.get(p, p) for p in known_stale}:
                    problems.append({"kind": "unread", "note": path, "group": "not indexed", "index": None,
                                     "expected": None, "found": None, "link": None})
            return problems

        return self.settle(judge)

    # -- preparing ----------------------------------------------------------

    def prepare(self, moves) -> dict:
        """The count before anything moves, and what is already known not to be rewritten."""
        self._planned = moves
        found, _ = self.settle(lambda found: found["stale"])
        links = found["links"]
        renamed = {m["from"]: m["from"].rsplit("/", 1)[-1] != m["to"].rsplit("/", 1)[-1] for m in moves}
        fragile = [row for row in links if row["group"].startswith("reference ") and row["target"] in renamed
                   and row["link"] and ("/" in row["link"] or renamed[row["target"]])]
        return {"links": links, "stale": found["stale"], "fragile": fragile,
                "mentions": self.vault.mentions([(m["from"], m["to"]) for m in moves])}

    def start(self, moves, approved) -> int:
        code = digest(moves)
        if approved != code:
            raise Refused(f"The approval code is not the one of this plan ({code}): an approval covers only the "
                          "plan that was shown. Run check again, show the plan and ask for a new yes.")
        if self.file.exists():
            raise Refused(f"The state file exists already: {self.file}. Use resume or back with it, or give "
                          "another file for a new plan.")
        clean = validate(self.vault, moves)
        ready = self.prepare(clean)
        self.state = {"version": VERSION, "vault": self.vault.root, "code": code, "moves": clean, "done": [],
                      "doing": None, "status": "running", "before": ready["links"], "stale": ready["stale"],
                      "accepted": [], "problems": []}
        self.save()
        self.out(f"Before: {tell(count(ready['links']))}")
        return self.go()

    def reconcile(self) -> None:
        """A run interrupted during a move: ask the vault whether it happened."""
        index, direction = self.state["doing"] or (None, None)
        if index is None:
            return
        move = self.moves[index]
        old, new = self.vault.kind(move["from"]), self.vault.kind(move["to"])
        if old == "file" and new is None:
            if index in self.state["done"]:
                self.state["done"].remove(index)
        elif new == "file" and old is None:
            if index not in self.state["done"]:
                self.state["done"].append(index)
        else:
            raise Refused(f"Cannot tell whether this move happened: {move['from']} -> {move['to']} "
                          f"(source: {old or 'nothing'}, destination: {new or 'nothing'}). Look at the vault.")
        self.state["doing"] = None
        self.save()

    def stop(self, problems, status="stopped") -> int:
        self.state["status"], self.state["problems"] = status, problems
        self.save()
        done, total = len(self.state["done"]), len(self.moves)
        self.out(f"STOPPED after {done} of {total} moves. The moves done stay where they are.")
        for problem in problems:
            self.out("  " + (problem["text"] if problem["kind"] == "move" else describe(problem)))
        self.out("Show this to the user and let them choose:\n"
                 f"  go on:    resume --state \"{self.file}\"  (add --accept to keep the problems as they are)\n"
                 f"  go back:  back --state \"{self.file}\"")
        self.write_report()
        return STOPPED

    # -- moving -------------------------------------------------------------

    def move(self, index, source, destination, direction) -> None:
        self.state["doing"] = [index, direction]
        self.save()
        result = self.vault.move(source, destination)
        if direction == "forward":
            self.state["done"].append(index)
        else:
            self.state["done"].remove(index)
        self.state["doing"] = None
        self.save()
        if result["destination"] != destination:
            raise CoreError(f"The file went to {result['destination']} instead of {destination}.")

    def go(self, accept=False) -> int:
        """The remaining moves, checking the links after each one."""
        if accept:
            _, problems = self.check_done()
            self.state["accepted"] += [problem_key(p) for p in problems]
            self.out(f"Accepted as they are: {len(problems)} problems.")
        elif self.state["done"]:
            _, problems = self.check_done()
            if problems:
                return self.stop(problems)
        self.state["status"], self.state["problems"] = "running", []
        self.save()
        for index, move in enumerate(self.moves):
            if index in self.state["done"]:
                continue
            try:
                self.move(index, move["from"], move["to"], "forward")
            except AppError:
                raise
            except CoreError as error:
                self.state["doing"] = None
                return self.stop([{"kind": "move", "text": f"MOVE REFUSED  {move['from']} -> {move['to']}: "
                                                           f"{error}"}])
            self.out(f"moved  {move['from']} -> {move['to']}")
            _, problems = self.check_done()
            if problems:
                return self.stop(problems)
        return self.finish()

    def finish(self) -> int:
        found, problems = self.check_done()
        left = [m for m in self.moves
                if self.vault.kind(m["from"]) == "file" and exact(m["from"]) != exact(m["to"])
                or self.vault.kind(m["to"]) != "file"]
        for m in left:
            problems.append({"kind": "move", "text": f"LEFT BEHIND  {m['from']} -> {m['to']}"})
        if problems:
            return self.stop(problems)
        self.state["status"] = "done"
        self.save()
        done = self.done_moves()
        self.out(f"Done: {len(done)} of {len(self.moves)} moves.")
        self.out(f"Before: {tell(count(self.state['before']))}")
        self.out(f"After:  {tell(count(found['links']))}")
        self.out(f"Link texts rewritten by Obsidian: {rewritten(self.state['before'], found['links'], done)}")
        if self.state["accepted"]:
            self.out(f"Problems accepted by the user and still there or since solved: {len(self.state['accepted'])}")
        self.out_mentions([(m["from"], m["to"]) for m in done])
        self.out_left(done)
        self.write_report(found["links"])
        return OK

    def back(self) -> int:
        """The inverse moves, last one first, then the count against the beginning."""
        self.reconcile()
        self.state["status"] = "going back"
        self.save()
        undone = []
        for index in list(reversed(self.state["done"])):
            move = self.moves[index]
            try:
                self.move(index, move["to"], move["from"], "back")
            except AppError:
                raise
            except CoreError as error:
                self.state["doing"] = None
                self.state["status"] = "stopped going back"
                self.save()
                self.out(f"STOPPED going back: {move['to']} -> {move['from']}: {error}\n"
                         "Show this to the user. Running back again goes on from here.")
                self.write_report()
                return STOPPED
            undone.append(move)
            self.out(f"moved back  {move['to']} -> {move['from']}")
        found, problems = self.check_done(ignore_accepted=False)
        self.out(f"At the beginning: {tell(count(self.state['before']))}")
        self.out(f"Now:              {tell(count(found['links']))}")
        self.out(f"Link texts written differently than at the beginning: "
                 f"{rewritten(self.state['before'], found['links'], [])}")
        self.out_mentions([(m["to"], m["from"]) for m in undone])
        self.state["status"], self.state["problems"] = "back", problems
        self.save()
        self.write_report(found["links"])
        if problems:
            self.out("The vault is NOT as at the beginning:")
            for problem in problems:
                self.out("  " + describe(problem))
            return STOPPED
        self.out("Every counted link leads where it led at the beginning.")
        return OK

    # -- telling ------------------------------------------------------------

    def out_mentions(self, pairs) -> None:
        for row in self.vault.mentions(pairs) if pairs else []:
            self.out(f"still written as text (Obsidian does not rewrite it): {row['path']} in {row['file']}")

    def out_left(self, done) -> None:
        folders = sorted({m["from"].rsplit("/", 1)[0] for m in done if "/" in m["from"]})
        files = self.vault.files() if folders else []
        for folder in folders:
            remaining = sum(1 for f in files if f.startswith(folder + "/"))
            self.out(f"source folder {folder}: " + (f"{remaining} files stay in it" if remaining
                                                     else "left empty (not deleted)"))

    def write_report(self, links=None) -> None:
        state = self.state
        lines = ["# Reorganisation report", "", f"Status: {state['status']}. State file: {self.file.name}.", "",
                 f"Links at the beginning: {tell(count(state['before']))}"]
        if links is not None:
            lines.append(f"Links now: {tell(count(links))}")
        lines += ["", "## Moves", "", "| # | From | To | Now |", "|---|---|---|---|"]
        for index, move in enumerate(self.moves):
            lines.append(f"| {index + 1} | {move['from']} | {move['to']} | "
                         f"{'moved' if index in state['done'] else 'at its old path'} |")
        if state["problems"]:
            lines += ["", "## Problems", ""]
            lines += ["- " + (p["text"] if p["kind"] == "move" else describe(p)) for p in state["problems"]]
        lines += ["", "To go back: run `back` with this state file; it does the inverse moves, last one first.", ""]
        self.file.with_name(self.file.name + ".report.md").write_text("\n".join(lines), encoding="utf-8")


def _under(path, root) -> bool:
    return os.path.normcase(str(path)).startswith(os.path.normcase(str(root)).rstrip(os.sep) + os.sep)


def tell(numbers) -> str:
    return f"{numbers['working']} working, {numbers['broken']} broken"


# ------------------------------------------------------------------ commands

def check(vault, plan_file, out=print, clock=time.monotonic, sleep=time.sleep) -> int:
    moves = load_plan(plan_file)
    clean = validate(vault, moves)
    ready = Run(vault, clock=clock, sleep=sleep, out=out).prepare(clean)
    out(f"Plan: {len(clean)} moves")
    folders = {}
    for move in clean:
        folders.setdefault(move["to"].rsplit("/", 1)[0] if "/" in move["to"] else "(vault root)", []).append(move)
    for folder, inside in sorted(folders.items()):
        out(f"  into {folder}")
        for move in inside:
            why = f"  ({move['reason']})" if move["reason"] else ""
            out(f"    {move['from']} -> {move['to'].rsplit('/', 1)[-1]}{why}")
    out(f"Links the moves can change: {tell(count(ready['links']))}")
    for path in ready["stale"]:
        out(f"  not counted (cannot be read by the app): {path}")
    for row in ready["links"]:
        if row["target"] is None:
            out(f"  already broken: {row['source']}" + (f" [{row['link']}]" if row["link"] else ""))
    for row in ready["fragile"]:
        out(f"MAY BREAK (Obsidian does not rewrite reference definitions): {row['source']} [{row['link']}]")
    for row in ready["mentions"]:
        out(f"WILL STAY (a path written as text is not rewritten): {row['path']} in {row['file']}")
    out(f"Approval code: {digest(moves)}")
    return OK


def status(run) -> int:
    run.load()
    state = run.state
    run.out(f"Status: {state['status']}; moves done: {len(state['done'])} of {len(run.moves)}")
    if state["doing"]:
        run.out("Interrupted during a move: resume or back will look at the vault first.")
    for problem in state["problems"]:
        run.out("  " + (problem["text"] if problem["kind"] == "move" else describe(problem)))
    return OK


def parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", help="configuration file of the vault")
    main_parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = main_parser.add_subparsers(dest="command", required=True)
    for name in ("check", "run", "resume", "back", "status"):
        command = sub.add_parser(name, parents=[common])
        if name in ("check", "run"):
            command.add_argument("plan")
        if name != "check":
            command.add_argument("--state", required=True)
        if name == "run":
            command.add_argument("--approved", required=True)
        if name == "resume":
            command.add_argument("--accept", action="store_true")
    return main_parser


def main(argv=None, vault=None, out=print, clock=time.monotonic, sleep=time.sleep) -> int:
    args = parser().parse_args(argv)
    try:
        vault = vault or Vault.from_config(args.config)
        vault.ensure_ready()
        if args.command == "check":
            return check(vault, args.plan, out, clock, sleep)
        run = Run(vault, args.state, clock, sleep, out)
        if args.command == "run":
            return run.start(load_plan(args.plan), args.approved)
        if args.command == "status":
            return status(run)
        run.load()
        if args.command == "back":
            return run.back()
        run.reconcile()
        if run.state["status"] in ("back", "going back", "stopped going back"):
            raise Refused("This run was taken back: make a new plan, or run back again to finish going back.")
        return run.go(args.accept)
    except Refused as error:
        out(f"REFUSED. {error}")
        return REFUSED
    except AppError as error:
        out(f"OBSIDIAN DID NOT ANSWER. {error}\nStop and report it: never move the files by other means. "
            "The state file, if any, keeps what was done.")
        return NO_APP
    except CoreError as error:
        out(f"REFUSED. {error}")
        return REFUSED


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        # Line by line: a long plan shows where it is.
        stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    sys.exit(main())
