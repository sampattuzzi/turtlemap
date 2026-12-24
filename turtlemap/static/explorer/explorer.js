import { codePanel, wireDetails } from '../blueprint/codepanel.js';
import { BlueprintControls, nodeById, nodesOnLine } from '../blueprint/controls.js';
import { buildFunctionScene } from '../blueprint/nodes.js';
import { boundsOf, flash, messageScene } from '../canvas/scene.js';
import { Viewport } from '../canvas/viewport.js';
import { setCommentPick } from '../comments/store.js';
import { CommentControls } from '../comments/controls.js';
import { FUNCTIONS, fnKey, lookup, net, symbolId } from '../core/data.js';
import { baseName, el } from '../core/dom.js';
import { PlaceMemory, loadPlace } from '../core/place.js';
import { ensureFunction } from '../core/project.js';
import { fileUnits, seenBox, setSeenListener, symbolUnits } from '../core/review.js';
import { crumbsFor, renderSide } from './sidebar.js';
import { filterButton, filterChip, labelFilterButton, lineFilter } from './filtermenu.js';
import { shell } from './toolbar.js';
import { startingTrail } from './trail.js';
import { netLabel, refOf } from '../map/boxes.js';
import { linkDetails } from '../map/links.js';
import { resetNet, revealHidden } from '../map/focus.js';
import { buildPackageScene } from '../map/packages.js';
import { netPanel } from '../map/panel.js';
export class Explorer {
  constructor(root, session) {
    this.session = session;
    const saved = loadPlace();
    const { trail, store, restored } = startingTrail(saved);
    this.trail = trail;
    this.store = store;
    this.place = new PlaceMemory(restored && saved.view && Number.isFinite(saved.view.s) ? saved.view : null);
    this.scene = null;
    this.relayouts = 0;
    this.previewed = null;
    this.goTo = (ref) => this.go(ref);
    this.buttons = explorerButtons(this);
    const b = this.buttons;
    this.ui = shell(root, { extraButtons: [b.openOther, b.reload, b.back, b.forward, b.foldAll, b.filter], onPick: this.goTo, onSettings: () => this.render(true), onCompared: () => session.waitForProject(), lineFilter: lineFilter(() => this.filterChanged()) });
    this.vp = new Viewport(this.ui.vpHost);
    this.vp.onMoved = () => this.rememberPlace();
    this.vp.onBackground = () => this.clearSelection();
    this.blueprints = new BlueprintControls(this);
    this.netCtx = this.mapContext();
    store.subscribe((change) => this.stateChanged(change));
    setSeenListener(() => this.chrome());
    this.ui.crumbs.after(el('span', { id: 'agent-chip', class: 'agent-chip', hidden: true }));
    this.comments = new CommentControls(this);
    this.render(false);
  }
  keys(e) {
    if (e.altKey && e.key === 'ArrowLeft') this.buttons.back.click();
    if (e.altKey && e.key === 'ArrowRight') this.buttons.forward.click();
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    this.comments.keys(e);
  }
  step(moved) {
    if (!moved) return;
    setCommentPick(null);
    this.render(false);
  }
  open(entry, selected = null) {
    this.trail.push(entry, selected);
    this.render(false);
  }
  go(ref) {
    setCommentPick(null);
    if (ref.folder) { this.showOnMap(`pkg:${ref.folder}`); return; }
    if (ref.id) { this.showOnMap(ref.id); return; }
    const sym = ref.sym ? lookup(ref) : null;
    if (sym && sym.kind === 'function') { this.open({ view: 'fn', path: ref.path, sym: ref.sym, open: new Set() }); return; }
    if (ref.sym) { this.showOnMap(`cls:${ref.path}:${ref.sym}`); return; }
    this.showOnMap(`mod:${ref.path}`);
  }
  showOnMap(id) {
    setCommentPick(null);
    const unhidden = revealHidden([id]);
    const moved = this.store.reveal([id]);
    if (this.trail.current.view !== 'net') { this.open({ view: 'net', focus: id }, id); return; }
    this.trail.selected = id;
    if (unhidden || moved || !this.scene.netRects.has(this.scene.shownBoxOf(id))) this.render(true);
    else this.selectionChanged();
    this.bringIntoView([id]);
  }
  bringIntoView(ids) {
    const scene = this.scene;
    if (!scene || !scene.netRects) return;
    const rects = ids.map((id) => scene.netRects.get(scene.shownBoxOf(id))).filter(Boolean);
    if (!rects.length) return;
    const vp = this.vp, box = boundsOf(rects);
    const view = { x: -vp.x / vp.s, y: -vp.y / vp.s, w: vp.host.clientWidth / vp.s, h: vp.host.clientHeight / vp.s };
    const inside = box.x >= view.x && box.y >= view.y && box.x + box.w <= view.x + view.w && box.y + box.h <= view.y + view.h;
    if (!inside) vp.frame(scene, box);
    rects.forEach((r) => flash(r.el));
  }
  mapShowing(ids, focus) {
    this.store.reveal(ids);
    return { view: 'net', focus };
  }
  stateChanged({ what, id }) {
    if (what === 'selection') { this.selectionChanged(); return; }
    if (what === 'code') { this.panel(); return; }
    this.rememberPlace();
    if (this.trail.current.view === 'net') this.keepInPlace(id, () => this.render(true));
    else this.chrome();
  }
  selectionChanged() {
    if (this.scene && this.scene.pin) this.scene.pin(this.trail.selectedId(), this.store.link);
    this.panel();
    this.chrome();
    this.rememberPlace();
  }
  filterChanged() {
    resetNet();
    this.render(true);
  }
  async projectChanged() {
    const c = this.trail.current;
    if (c.view === 'fn') {
      c.error = null;
      try { await ensureFunction(c); } catch (error) { c.error = error.message; }
    }
    if (this.trail.current !== c) return;
    this.trail.selected = refreshedPick(this.trail.selected);
    resetNet();
    this.render(true);
  }
  keepInPlace(id, change) {
    const vp = this.vp;
    const box = (scene) => scene && scene.netRects && scene.netRects.get(scene.shownBoxOf ? scene.shownBoxOf(id) : id);
    const before = box(this.scene);
    const x0 = before ? vp.x + before.x * vp.s : null, y0 = before ? vp.y + before.y * vp.s : null;
    change();
    const after = box(this.scene);
    if (before && after) { vp.x = x0 - after.x * vp.s; vp.y = y0 - after.y * vp.s; vp.apply(); }
  }
  followLink(a, b) {
    this.store.selectLink(a, b);
    this.bringIntoView([a, b]);
  }
  preview(fill) {
    const ex = this.ui.right.querySelector(':scope > .code-panel > .explain');
    if (!ex) return;
    if (!fill) {
      if (this.previewed) ex.replaceChildren(...this.previewed);
      this.previewed = null;
      return;
    }
    if (!this.previewed) this.previewed = [...ex.childNodes];
    const box = el('div');
    fill(box);
    ex.replaceChildren(...box.childNodes);
  }
  unpickWires() { document.querySelectorAll('.wire.picked').forEach((path) => path.classList.remove('picked')); }
  clearSelection() {
    this.unpickWires();
    this.trail.selected = null;
    setCommentPick(null);
    document.querySelectorAll('.node.selected').forEach((n) => n.classList.remove('selected'));
    this.selectionChanged();
  }
  selectNode(n, v, sym) {
    this.unpickWires();
    document.querySelectorAll('.node.selected').forEach((q) => q.classList.remove('selected'));
    if (v) v.el.classList.add('selected');
    this.trail.selected = { n, sym };
    this.panel();
    showOnPhone(this.ui.right);
  }
  focusNode(sym, id) {
    const hit = nodeById(this.scene, sym, id);
    if (!hit) return;
    this.selectNode(hit.n, hit.v, sym);
    this.vp.frame(hit.scene, hit.v.headH ? { x: hit.v.x, y: hit.v.y, w: hit.v.headW, h: hit.v.headH } : hit.v);
    flash(hit.v.el);
  }
  revealLine(sym, line) {
    const found = nodesOnLine(this.scene, sym, line);
    if (!found.length) return;
    const at = found.findIndex((f) => f.v.el.classList.contains('selected'));
    const next = found[(at + 1) % found.length];
    this.selectNode(next.n, next.v, sym);
    this.vp.frame(next.scene, next.v.headH ? { x: next.v.x, y: next.v.y, w: next.v.headW, h: next.v.headH } : next.v);
    flash(next.v.el);
  }
  mapContext() {
    const actions = {
      refresh: () => { if (this.trail.current.view !== 'fn') this.panel(); },
      go: this.goTo,
      show: (id) => this.showOnMap(id),
      toggle: (id) => this.store.toggle(id),
      watch: (id) => this.store.watch(id),
      watched: () => this.store.watched,
      toggleLines: (key) => this.store.toggleLines(key),
      followLink: (a, b) => this.followLink(a, b),
      linkTo: (other) => { const from = this.trail.selectedId(); if (from) this.followLink(from, other); },
      selectedLink: () => this.store.link,
      hoverLink: (other) => { const from = this.trail.selectedId(); if (this.scene && this.scene.hoverBetween) this.scene.hoverBetween(from, other); },
      previewLinks: (pairs) => this.preview(pairs && ((ex) => linkDetails(ex, pairs, actions))),
      selectedId: () => this.trail.selectedId(),
      select: (id) => {
        this.store.select(id);
        showOnPhone(this.ui.right);
      },
    };
    return actions;
  }
  panel() {
    const { ui, trail, store } = this;
    this.previewed = null;
    if (trail.current.view !== 'fn') {
      netPanel(ui.right, { selected: trail.selectedId(), link: store.link, shown: codeShown(store, trail.selectedId()), lines: store.lines }, this.netCtx);
      this.comments.decorate();
      return;
    }
    const ctx = { ...this.blueprints.context('root'), activate: this.goTo, show: (id) => this.showOnMap(id), reveal: (sym, line) => this.revealLine(sym, line), focus: (sym, id) => this.focusNode(sym, id), pickWire: (sym, edge) => this.pickWire(sym, edge), callers: (ref) => this.blueprints.callSites.section(ref) };
    if (trail.selected && trail.selected.n) codePanel(ui.right, trail.selected.sym, trail.selected.n, ctx);
    else codePanel(ui.right, lookup(trail.current), null, ctx);
    this.comments.decorate();
  }
  chrome() { paintFrame(this.ui, this.trail.current, this.goTo, this.store, activeIdOf(this.trail)); }
  rememberPlace() { this.place.remember(this.trail, this.vp); }
  render(keepView) {
    const c = this.trail.current;
    updateButtons(this.buttons, this.trail);
    this.chrome();
    if (c.view !== 'net' && !FUNCTIONS.has(fnKey(c))) this.renderLoading(c, keepView);
    else this.renderScene(c, keepView);
  }
  renderLoading(c, keepView) {
    const vp = this.vp;
    const still = () => this.trail.current === c;
    if (!c.error) ensureFunction(c).then(() => { if (still()) this.render(keepView === 'relayout' ? true : keepView); }, (err) => { c.error = err.message; if (still()) this.render(keepView); });
    if (c.error) this.place.forget();
    this.scene = messageScene(c.error ? `Could not draw ${c.sym}: ${c.error}` : `Reading ${c.sym}…`);
    vp.setScene(this.scene, 'none'); vp.s = 1; vp.x = 40; vp.y = 40; vp.apply();
    this.panel();
  }
  renderScene(c, keepView) {
    const vp = this.vp;
    const isNet = c.view === 'net';
    const keep = { x: vp.x, y: vp.y, s: vp.s };
    this.scene = isNet ? buildPackageScene(this.store, this.netCtx, this.store.filter()) : buildFunctionScene(lookup(c), this.blueprints.context('root'));
    placeMapChips(this.ui.vpHost, isNet ? filterChip(() => this.filterChanged()) : null);
    if (!isNet) this.blueprints.callSites.restoreArrival(c);
    vp.setScene(this.scene, keepView ? 'none' : 'start');
    if (keepView) { Object.assign(vp, keep); vp.apply(); }
    else if (isNet && c.focus) zoomToFocus(vp, this.scene, c.focus);
    this.place.restore(vp);
    this.panel();
    this.rememberPlace();
    this.watchRelayout(c, keepView);
  }
  previewWires(wires, scene) {
    this.preview(wires && ((ex) => wireDetails(ex, wires, this.wireContext(scene))));
  }
  pickWires(wires, scene) {
    this.trail.selected = null;
    this.unpickWires();
    document.querySelectorAll('.node.selected').forEach((n) => n.classList.remove('selected'));
    this.panel();
    const ex = this.ui.right.querySelector(':scope > .code-panel > .explain');
    if (ex) { ex.replaceChildren(); wireDetails(ex, wires, this.wireContext(scene)); }
    showOnPhone(this.ui.right);
  }
  wireContext(scene) {
    return { focus: (id) => this.focusNode(scene.fnSym, id), show: (id) => this.showOnMap(id) };
  }
  pickWire(sym, edge) {
    const hit = nodeById(this.scene, sym, edge.from);
    const wire = hit && hit.scene.wires.find((w) => isWireOf(w, edge));
    if (wire) hit.scene.pickWire(wire); else this.focusNode(sym, edge.from);
  }
  watchRelayout(c, keepView) {
    this.relayouts = keepView === 'relayout' ? this.relayouts + 1 : 0;
    const sizes = this.scene.sizes || this.scene.nodes.map((n) => ({ el: n.el, w: n.w, h: n.h }));
    if (this.relayouts < 3) watchSizes(sizes, () => { if (this.trail.current === c) this.render('relayout'); });
  }
}
function isWireOf(wire, edge) {
  if (wire.a.data.id !== edge.from || wire.b.data.id !== edge.to) return false;
  return edge.tp === undefined ? wire.cls === 'exec' && wire.ak === edge.fp : wire.ak === `out:${edge.fp}` && wire.bk === `in:${edge.tp}`;
}
function activeIdOf(trail) {
  const c = trail.current;
  if (c.view === 'fn') return symbolId({ path: c.path, sym: c.sym });
  return trail.selectedId() || c.focus || null;
}
function codeShown(store, selectedId) {
  const shown = new Set(store.open);
  if (!selectedId) return shown;
  const chain = net().chain(selectedId);
  const module = chain.find((n) => n.kind === 'module');
  if (module) shown.add(module.id);
  for (const n of chain) if (n.kind === 'class') shown.add(n.id);
  return shown;
}
function refreshedPick(selected) {
  if (!selected || !selected.n || !selected.sym) return selected;
  const ref = refOf(selected.sym);
  const sym = lookup(ref), data = FUNCTIONS.get(fnKey(ref));
  const node = sym && data && data.graph.nodes.find((n) => n.id === selected.n.id);
  return node ? { n: { ...node, ins: node.ins || [], outs: node.outs || [] }, sym } : null;
}
function explorerButtons(explorer) {
  const button = (title, label, onclick) => el('button', { class: 'btn', title, onclick }, label);
  return {
    back: button('Back (Alt+←)', '←', () => explorer.step(explorer.trail.back())),
    forward: button('Forward (Alt+→)', '→', () => explorer.step(explorer.trail.forward())),
    foldAll: button('Fold every open node back up', '⊟ Fold all', () => { [...explorer.trail.current.open].forEach((key) => explorer.blueprints.fold(key)); explorer.render(true); }),
    openOther: button('Open another project folder', 'Open…', () => explorer.session.showWelcome()),
    reload: button('Read the project again after editing code', '↻ Reload', () => explorer.session.reload()),
    filter: filterButton(() => explorer.filterChanged()),
  };
}
function updateButtons(buttons, trail) {
  const view = trail.current.view;
  buttons.back.disabled = !trail.canGoBack;
  buttons.forward.disabled = !trail.canGoForward;
  buttons.foldAll.hidden = view !== 'fn';
  buttons.filter.hidden = view === 'fn';
  labelFilterButton(buttons.filter);
}
function paintFrame(ui, c, onPick, store, activeId) {
  const isNet = c.view === 'net';
  const near = isNet && activeId && net().nodes.has(activeId) ? net().chain(activeId) : [];
  const focusPath = isNet ? (near.find((n) => n.kind === 'module') || {}).path || null : c.path;
  const focusFolder = isNet && !focusPath && activeId && activeId.startsWith('pkg:') ? activeId.slice(4) : null;
  renderSide(ui.left, { currentPath: focusPath, currentSym: isNet ? null : c.sym, currentFolder: focusFolder, activeId, onPick, store, filter: store.filter() });
  crumbsFor(ui.crumbs, focusPath, isNet ? null : c.sym, onPick, crumbExtra(c, focusPath, store));
}
function crumbExtra(c, focusPath, store) {
  const isNet = c.view === 'net';
  const note = isNet ? [store.folded.size ? `· ${store.folded.size} folded` : '', store.open.size ? `· ${store.open.size} open` : ''].filter(Boolean).join(' ') || null : c.open.size ? `· ${c.open.size} unfolded` : null;
  const watching = store.watched && net().nodes.has(store.watched) ? el('button', { class: 'crumb-watch', title: 'Show everything again', onclick: () => store.watch(store.watched) }, `· only what ${netLabel(store.watched)} links to ✕`) : null;
  const units = isNet ? (focusPath ? fileUnits(focusPath) : []) : symbolUnits(c);
  const seen = units.length ? el('label', { class: 'seen-toggle', title: 'Tick once you have reviewed these changes' }, seenBox(units, isNet ? baseName(focusPath) : c.sym), isNet ? 'File seen' : 'Seen') : null;
  return note || seen || watching ? el('span', { class: 'crumb-extra' }, note, watching, seen) : null;
}
function placeMapChips(host, kindChip) {
  host.querySelectorAll('.show-chip').forEach((chip) => chip.remove());
  if (kindChip) host.append(kindChip);
}
function zoomToFocus(vp, scene, focus) {
  const box = scene.el.querySelector(`.nb[data-id="${CSS.escape(focus)}"]`);
  const r = scene.netRects && scene.netRects.get(focus);
  vp.fit();
  if (r && vp.s < 0.6) { vp.s = 0.85; vp.x = 40 - r.x * vp.s; vp.y = 60 - r.y * vp.s; vp.apply(); }
  if (box) box.classList.add('flash');
}
function showOnPhone(panel) { if (window.innerWidth <= 760) panel.hidden = false; }
let sizeWatcher = null;
function watchSizes(entries, relayout) {
  if (sizeWatcher) sizeWatcher.disconnect();
  if (typeof ResizeObserver === 'undefined') return;
  let pending = false;
  sizeWatcher = new ResizeObserver(() => {
    if (pending) return;
    if (!entries.some((s) => s.el.offsetParent && (Math.abs(s.el.offsetWidth - s.w) > 1 || Math.abs(s.el.offsetHeight - s.h) > 1))) return;
    pending = true; sizeWatcher.disconnect(); requestAnimationFrame(relayout);
  });
  entries.forEach((s) => sizeWatcher.observe(s.el));
}
