const { patch = {}, order, app: look, save } = utils.input;
if (!save) {
  const api = ea.getExcalidrawAPI();
  let els = api.getSceneElements().map((e) => patch[e.id]
    ? { ...e, ...patch[e.id], version: e.version + 1, versionNonce: Math.floor(Math.random() * 2 ** 31) } : e);
  if (order) {
    const place = new Map(order.map((id, i) => [id, i]));
    els = els.sort((a, b) => place.get(a.id) - place.get(b.id)).map((e) => ({ ...e, index: undefined }));
  }
  api.updateScene(look ? { elements: els, appState: look } : { elements: els });
}
await ea.targetView.forceSave(true);
return { patched: Object.keys(patch).length };
