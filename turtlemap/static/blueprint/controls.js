import { CallSites } from './callsites.js';
import { OPEN_ICON, buildFunctionScene } from './nodes.js';
import { calledRef } from '../core/callers.js';
import { FUNCTIONS, fnKey, lookup } from '../core/data.js';
import { el } from '../core/dom.js';
import { ensureFunction, shortFile } from '../core/project.js';
export class BlueprintControls {
  constructor(explorer) {
    this.explorer = explorer;
    this.unfolding = [];
    this.callSites = new CallSites(explorer);
  }
  context(owner) {
    const explorer = this.explorer;
    return {
      openButton: (n) => this.openButton(unfoldKey(owner, n)),
      callSiteButton: (n, pin) => this.callSites.button(n, pin),
      activate: (ref, n, v) => { const btn = v && v.el.querySelector(':scope > .box > .syn-rows [data-unfold]'); if (btn) btn.click(); else explorer.go(ref); },
      select: (n, v, sym) => explorer.selectNode(n, v, sym),
      previewWires: (wires, scene) => explorer.previewWires(wires, scene),
      pickWires: (wires, scene) => explorer.pickWires(wires, scene),
      frame: (scene, box) => explorer.vp.frame(scene, box),
      afterNode: (n, v) => {
        if (!n.target || n.kind === 'entry') return;
        const embed = this.embed(unfoldKey(owner, n), calledRef(n));
        if (!embed) return;
        v.el.querySelector('.embed-slot').append(embed.el);
        v.unfolded = embed.scene;
      },
    };
  }
  openButton(key) {
    const isOpen = this.explorer.trail.current.open.has(key);
    return el('button', { class: `open ${isOpen ? 'on' : ''}`, 'data-unfold': key, title: isOpen ? 'Fold away' : 'Unfold here', html: OPEN_ICON, onclick: (e) => { e.stopPropagation(); this.toggle(key, e.currentTarget); } });
  }
  toggle(key, button) {
    const { vp } = this.explorer;
    const open = this.explorer.trail.current.open;
    const before = button.closest('.node').getBoundingClientRect();
    const opening = !open.has(key);
    if (opening) open.add(key); else [...open].forEach((k) => { if (k.startsWith(key)) this.fold(k); });
    this.explorer.render(true);
    const after = document.querySelector(`[data-unfold="${CSS.escape(key)}"]`);
    if (!after) return;
    const moved = after.closest('.node').getBoundingClientRect();
    vp.x += before.left - moved.left; vp.y += before.top - moved.top; vp.apply();
    const embed = opening ? after.closest('.node').querySelector('.embed') : null;
    if (embed) this.bringIntoView(embed);
  }
  fold(key) {
    const { open, standIns } = this.explorer.trail.current;
    open.delete(key);
    if (standIns) standIns.delete(key);
  }
  bringIntoView(embed) {
    const { vp, ui } = this.explorer;
    const er = embed.getBoundingClientRect(), hr = ui.vpHost.getBoundingClientRect();
    if (er.right > hr.right - 20) vp.x -= Math.max(0, Math.min(er.right - hr.right + 40, er.left - hr.left - 20));
    if (er.bottom > hr.bottom - 70) vp.y -= Math.max(0, Math.min(er.bottom - hr.bottom + 90, er.top - hr.top - 60));
    vp.apply();
  }
  embed(key, called) {
    const explorer = this.explorer;
    const { open, standIns } = explorer.trail.current;
    if (!open.has(key)) return null;
    const standIn = standIns && standIns.get(key);
    const ref = standIn || called;
    const sym = lookup(ref);
    if (!sym || sym.kind !== 'function') return null;
    const wrap = el('div', { class: 'embed' });
    wrap.append(el('div', { class: 'embed-label' },
      el('span', {}, ref.path !== explorer.trail.current.path ? `↗ ${shortFile(ref.path)} · ${sym.qual}` : sym.qual),
      standIn ? el('span', { class: 'embed-through', title: 'The call names the base method; this is one of the methods it can run' }, `one way to run ${called.sym}`) : null,
      el('button', { class: 'btn small go-into', title: 'Make this the whole view', onclick: (e) => { e.stopPropagation(); explorer.go(ref); } }, 'Go into ↘')));
    const body = this.embedBody(key, ref, sym);
    wrap.append(body.el);
    return { el: wrap, scene: body.scene };
  }
  embedBody(key, ref, sym) {
    if (!FUNCTIONS.has(fnKey(ref))) {
      const note = embedNote('Reading…');
      ensureFunction(ref).then(() => this.explorer.render(true), (err) => { note.textContent = err.message; });
      return { el: note, scene: null };
    }
    const id = ref.path + ref.sym;
    if (this.unfolding.includes(id) || this.unfolding.length > 5) return { el: embedNote('Already unfolded further out.'), scene: null };
    this.unfolding.push(id);
    const inner = buildFunctionScene(sym, this.context(key));
    this.unfolding.pop();
    return { el: inner.el, scene: inner };
  }
}
export function nodesOnLine(scene, sym, line) {
  const found = [];
  gatherNodes(scene, sym, found);
  const earlier = found.filter((f) => f.n.line && f.n.diff !== 'removed' && f.n.line <= line);
  if (!earlier.length) return [];
  const nearest = Math.max(...earlier.map((f) => f.n.line));
  return earlier.filter((f) => f.n.line === nearest);
}
export function nodeById(scene, sym, id) {
  const found = [];
  gatherNodes(scene, sym, found);
  return found.find((f) => f.n.id === id) || null;
}
export function viewOfElement(scene, element) {
  for (const v of scene.nodes) {
    if (v.el === element) return { n: v.data, v, scene };
    const inner = v.unfolded && viewOfElement(v.unfolded, element);
    if (inner) return inner;
  }
  return null;
}
function gatherNodes(scene, sym, found) {
  for (const v of scene.nodes) {
    if (sameFunction(scene.fnSym, sym)) found.push({ n: v.data, v, scene });
    if (v.unfolded) gatherNodes(v.unfolded, sym, found);
  }
}
function sameFunction(a, b) { return Boolean(a && b) && a.file === b.file && a.qual === b.qual; }
export function unfoldKey(owner, n) { return `${owner}>${n.target.path}::${n.target.sym}@${n.line || ''}:${n.title}`; }
function embedNote(text) { return el('div', { class: 'note', style: 'padding:30px 10px 6px' }, text); }
