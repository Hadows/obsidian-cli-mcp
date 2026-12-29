"""Fixed JavaScript templates run inside the app through the `eval` command.

No caller text is ever part of the code: the only variable part is one JSON object of arguments.
Each template is the body of an async function receiving that object as A.
"""

import json

_PRELUDE = r"""
const fail = (code, message) => { const e = new Error(message); e.code = code; throw e; };
// fold and exact are the functions of core/paths.py. Both sides of a comparison go through them here.
const per = (p, change) => Array.from(p.normalize("NFC"), change).join("").replace(/\u03c2/g, "\u03c3").normalize("NFC");
const fold = p => per(p, c => c.toLowerCase().toUpperCase().toLowerCase());
const exact = p => per(p, c => c.toLowerCase());
const under = (l, f) => l === f || l.startsWith(f + "/");
const OFF = A.off.map(fold), VISIBLE = A.visible.map(exact);
const off = p => OFF.some(o => under(fold(p), o));
const shown = p => !off(p) && !p.split("/").some(s => s.startsWith(".")) &&
  (VISIBLE.length === 0 || VISIBLE.some(v => under(exact(p), v)));
const node = p => { const f = app.vault.getAbstractFileByPath(p); if (!f) fail("not_found", "Not found: " + p); return f; };
const file = p => { const f = node(p); if (f.children) fail("is_folder", "It is a folder: " + p); return f; };
const parents = async p => { const parts = p.split("/").slice(0, -1); let current = "";
  for (const part of parts) { current = current ? current + "/" + part : part;
    if (!(await app.vault.adapter.exists(current))) await app.vault.createFolder(current); } };
const trashOption = () => app.vault.getConfig("trashOption") || "system";
"""

_WRAPPER = """(async (A) => { try {
const base = app.vault.adapter.getBasePath().replace(/\\\\/g, "/").toLowerCase();
if (base !== A.base.toLowerCase()) return JSON.stringify({ok: false, code: "wrong_vault", error: "another vault is open"});
%s
%s
} catch (e) { return JSON.stringify({ok: false, code: e.code || "app_error", error: String((e && e.message) || e)}); } })(%s)"""


def build(name: str, args: dict) -> str:
    body = TEMPLATES[name]
    payload = json.dumps(args, ensure_ascii=False).replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return _WRAPPER % (_PRELUDE, "const data = await (async () => {%s})();\n"
                       "return JSON.stringify({ok: true, data: data === undefined ? null : data});" % body, payload)


TEMPLATES = {}

TEMPLATES["info"] = r"""
const active = app.workspace.getActiveFile();
const excalidraw = app.plugins.manifests["obsidian-excalidraw-plugin"];
return {version: require("electron").ipcRenderer.sendSync("version"),
  excalidraw: excalidraw ? excalidraw.version : null,
  ready: app.workspace.layoutReady, trash: trashOption(),
  updates_links: !!app.vault.getConfig("alwaysUpdateLinks"),
  active_file: active && shown(active.path) ? active.path : null};
"""

TEMPLATES["stat"] = r"""
const f = app.vault.getAbstractFileByPath(A.path);
const exists = await app.vault.adapter.exists(A.path);
return {exists, kind: f ? (f.children ? "folder" : "file") : null, trash: trashOption()};
"""

TEMPLATES["resolve"] = r"""
const matches = app.vault.getFiles().filter(f => shown(f.path) &&
  (exact(f.name) === exact(A.name) || (f.extension === "md" && exact(f.basename) === exact(A.name))));
return matches.map(f => f.path);
"""

TEMPLATES["read"] = r"""
return await app.vault.read(file(A.path));
"""

TEMPLATES["write"] = r"""
if (A.mode === "create") {
  if (await app.vault.adapter.exists(A.path)) fail("exists", "Already exists: " + A.path);
  await parents(A.path);
  await app.vault.create(A.path, A.content);
  return null;
}
await app.vault.process(file(A.path), data => {
  if (A.mode === "overwrite") return A.content;
  const gap = A.inline ? "" : "\n";
  if (A.mode === "append") return data + gap + A.content;
  const front = data.match(/^---\r?\n(?:[\s\S]*?\r?\n)?---[ \t]*(\r?\n|$)/);
  const at = front ? front[0].length : 0;
  return data.slice(0, at) + A.content + gap + data.slice(at);
});
return null;
"""

TEMPLATES["edit"] = r"""
const target = file(A.path);
const written = await app.vault.process(target, data => {
  let before = A.old, after = A.new;
  if (data.indexOf(before) < 0 && data.includes("\r\n")) {
    before = before.replace(/\r\n/g, "\n").replace(/\n/g, "\r\n");
    after = after.replace(/\r\n/g, "\n").replace(/\n/g, "\r\n");
  }
  const at = data.indexOf(before);
  if (at < 0) fail("edit_missing", "The old text was not found. Nothing was written.");
  if (data.indexOf(before, at + 1) >= 0)
    fail("edit_repeated", "The old text is found more than once: give a longer passage. Nothing was written.");
  return data.slice(0, at) + after + data.slice(at + before.length);
});
if ((await app.vault.read(target)) !== written) fail("verify", "The note does not hold the edited text after writing.");
return null;
"""

TEMPLATES["move_check"] = r"""
const source = node(A.path);
if (!app.vault.getConfig("alwaysUpdateLinks"))
  fail("links_setting", "Obsidian is not set to update links automatically (Files and links): a dialog would open. Nothing was moved.");
const moved = new Set();
const walk = x => { if (x.children) x.children.forEach(walk); else moved.add(x.path); };
walk(source);
let protectedLink = false;
for (const [from, targets] of Object.entries(app.metadataCache.resolvedLinks))
  if (off(from) && Object.keys(targets).some(t => moved.has(t))) protectedLink = true;
for (const f of app.vault.getMarkdownFiles()) {
  if (!off(f.path)) continue;
  const c = app.metadataCache.getFileCache(f) || {};
  for (const ref of [...(c.links || []), ...(c.embeds || []), ...(c.frontmatterLinks || [])]) {
    const to = app.metadataCache.getFirstLinkpathDest(ref.link.split("#")[0], f.path);
    if (to && moved.has(to.path)) protectedLink = true;
  }
}
if (protectedLink)
  fail("protected_link", "A protected note links to what you are moving, and moving it would rewrite that note. The user must do this move by hand.");
return {folder: !!source.children, files: moved.size};
"""

TEMPLATES["move_folder"] = r"""
const source = node(A.path);
await parents(A.destination);
await app.fileManager.renameFile(source, A.destination);
return null;
"""

TEMPLATES["parents"] = r"""
await parents(A.path);
return null;
"""

TEMPLATES["trash"] = r"""
await app.vault.trash(node(A.path), trashOption() === "system");
return null;
"""

TEMPLATES["embeds_off"] = r"""
const f = file(A.path);
if (Object.keys(app.metadataCache.resolvedLinks[f.path] || {}).some(off)) return true;
const c = app.metadataCache.getFileCache(f) || {};
return [...(c.links || []), ...(c.embeds || []), ...(c.frontmatterLinks || [])].some(ref => {
  const to = app.metadataCache.getFirstLinkpathDest(ref.link.split("#")[0], f.path);
  return !!to && off(to.path);
});
"""

TEMPLATES["unresolved"] = r"""
const out = {};
for (const [from, links] of Object.entries(app.metadataCache.unresolvedLinks)) {
  if (!shown(from) || (A.path && from !== A.path)) continue;
  for (const target of Object.keys(links)) {
    if (off(target)) continue;
    (out[target] = out[target] || []).push(from);
  }
}
return out;
"""

TEMPLATES["tags"] = r"""
const counts = {};
for (const f of app.vault.getMarkdownFiles()) {
  if (!shown(f.path) || (A.folder && !under(exact(f.path), exact(A.folder)))) continue;
  const c = app.metadataCache.getFileCache(f);
  if (!c) continue;
  const tags = new Set((c.tags || []).map(t => t.tag));
  let front = c.frontmatter && (c.frontmatter.tags ?? c.frontmatter.tag);
  if (typeof front === "string") front = front.split(/[,\s]+/);
  for (const t of front || []) if (t) tags.add("#" + String(t).replace(/^#/, ""));
  for (const t of tags) counts[t] = (counts[t] || 0) + 1;
}
return counts;
"""

TEMPLATES["set_property"] = r"""
const target = file(A.path);
await app.fileManager.processFrontMatter(target, front => { front[A.name] = A.value; });
return null;
"""

TEMPLATES["theme"] = r"""
return document.body.classList.contains("theme-dark") ? "dark" : "light";
"""

TEMPLATES["measure"] = r"""
const context = document.createElement("canvas").getContext("2d");
context.font = A.font;
return A.texts.map(t => context.measureText(t).width);
"""

# A tab that is not loaded yet has no view.file: its state says which file it holds.
_LEAVES = r"""
const leaves = app.workspace.getLeavesOfType("excalidraw")
  .filter(l => (l.view.file?.path ?? l.getViewState().state?.file) === A.path);
"""

TEMPLATES["drawing_tabs"] = _LEAVES + r"""
return leaves.map(l => l.id);
"""

TEMPLATES["close_tabs"] = _LEAVES + r"""
let closed = 0;
for (const leaf of leaves) {
  if (A.keep.includes(leaf.id)) continue;
  if (leaf.view.forceSave) await leaf.view.forceSave(true);
  leaf.detach();
  closed++;
}
return closed;
"""

TEMPLATES["remove_own_file"] = r"""
const f = app.vault.getAbstractFileByPath(A.path);
if (f) await app.vault.delete(f);
return null;
"""
