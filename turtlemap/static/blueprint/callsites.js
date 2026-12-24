import { nodeById, unfoldKey, viewOfElement } from './controls.js';
import { flash, plain } from '../canvas/scene.js';
import { callSites, callersOf } from '../core/callers.js';
import { lookup } from '../core/data.js';
import { el } from '../core/dom.js';
import { shortFile } from '../core/project.js';
const ENTER_ICON = '<svg width="11" height="11" viewBox="0 0 12 12"><path d="M10.5 10.5L3 3M3 8.5V3h5.5" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>';
const LEAVE_ICON = '<svg width="11" height="11" viewBox="0 0 12 12"><path d="M1.5 10.5L9 3M3.5 3H9v5.5" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>';
const POPOVER_WIDTH = 440;
const NO_SITES = { sites: [], onlyBase: false };
const CONTEXT = { left: 260, above: 60, width: 640, height: 480 };
export class CallSites {
  constructor(explorer) {
    this.explorer = explorer;
  }
  button(n, pin) {
    const end = n.kind === 'entry' ? { side: 'in', pin } : { side: 'out', pin: null };
    const title = end.side === 'out' ? 'Open the call this returns to' : pin ? `Open the call that passes ${plain(pin)}` : 'Open the call to this function';
    return el('button', { class: 'call-site', 'data-call-site': pin || '', title, html: end.side === 'in' ? ENTER_ICON : LEAVE_ICON, onclick: (e) => { e.stopPropagation(); this.follow(e.currentTarget, end); } });
  }
  async follow(button, end) {
    const embed = button.closest('.embed');
    if (embed) { this.arrive(viewOfElement(this.explorer.scene, embed.closest('.node')), end); return; }
    const entry = this.explorer.trail.current;
    const ref = { path: entry.path, sym: entry.sym };
    const callers = callersOf(ref);
    if (callers.length === 1 && callers[0].sym && !callers[0].through) {
      const { sites: [site, another] } = await callSites(callers[0]).catch(() => NO_SITES);
      if (this.explorer.trail.current !== entry) return;
      if (site && !another) { this.open(callers[0], site, end); return; }
    }
    this.list(button, callers, end);
  }
  section(ref) {
    const callers = callersOf(ref);
    if (!callers.length) return noCallers();
    const rows = el('div', { class: 'call-list' });
    this.addRows(rows, rows, callers, { side: 'in', pin: null }, ref);
    return rows;
  }
  open(caller, site, end, ref = this.explorer.trail.current) {
    closePopovers();
    const { explorer } = this;
    const unfolded = unfoldKey('root', site);
    const from = explorer.trail.current;
    const isShown = ref.path === from.path && ref.sym === from.sym;
    const outwards = (key) => unfolded + key.slice('root'.length);
    const standIns = new Map([...((isShown && from.standIns) || [])].map(([key, standIn]) => [outwards(key), standIn]));
    if (caller.through) standIns.set(unfolded, { path: ref.path, sym: ref.sym });
    explorer.open({ view: 'fn', path: caller.ref.path, sym: caller.ref.sym, open: new Set([unfolded, ...(isShown ? [...from.open].map(outwards) : [])]), standIns, arrived: { id: site.id, end } });
    this.arrive(nodeById(explorer.scene, lookup(caller.ref), site.id), end);
  }
  arrive(hit, end) {
    if (!hit) return;
    const { explorer } = this;
    explorer.selectNode(hit.n, hit.v, hit.scene.fnSym);
    markArrival(hit, end);
    const { v } = hit;
    explorer.vp.frame(hit.scene, { x: v.x - CONTEXT.left, y: v.y - CONTEXT.above, w: Math.min(v.w, CONTEXT.width) + CONTEXT.left, h: Math.min(v.h, CONTEXT.height) + CONTEXT.above });
    flash(v.el);
  }
  restoreArrival(entry) {
    if (!entry.arrived) return;
    const hit = nodeById(this.explorer.scene, lookup(entry), entry.arrived.id);
    if (hit) markArrival(hit, entry.arrived.end);
  }
  list(button, callers, end) {
    closePopovers();
    const at = button.getBoundingClientRect();
    const left = Math.max(12, Math.min(at.left, window.innerWidth - POPOVER_WIDTH - 12));
    const rows = el('div', { class: 'call-list' });
    const popover = el('div', { class: 'popover call-sites', style: `top:${at.bottom + 6}px; left:${left}px`, onclick: (e) => e.stopPropagation() },
      el('div', { class: 'popover-title' }, callers.length ? 'Called from' : 'No caller found'), callers.length ? rows : noCallers());
    document.body.append(popover);
    popover.style.top = `${Math.max(12, Math.min(at.bottom + 6, window.innerHeight - popover.offsetHeight - 12))}px`;
    this.addRows(popover, rows, callers, end);
  }
  addRows(holder, rows, callers, end, ref) {
    const waiting = callers.map((caller) => {
      const row = el('div', {}, this.callerRow(caller, null, end, ref));
      rows.append(row);
      return { caller, row };
    });
    requestAnimationFrame(() => this.fillIn(holder, waiting, end, ref));
  }
  async fillIn(holder, waiting, end, ref) {
    for (const { caller, row } of waiting) {
      if (!holder.isConnected) return;
      const { sites, onlyBase } = await callSites(caller).catch(() => NO_SITES);
      if (onlyBase) row.remove();
      else if (sites.length) row.replaceChildren(...sites.map((site) => this.callerRow(caller, site, end, ref)));
    }
  }
  callerRow(caller, site, end, ref) {
    const line = site ? site.line : caller.sym ? caller.sym.line : null;
    const follow = () => { if (site) this.open(caller, site, end, ref); else { closePopovers(); this.explorer.go(caller.sym ? caller.ref : { id: caller.id }); } };
    return el('button', { class: 'call-row', 'data-caller': caller.id, title: caller.ref.path, onclick: follow },
      el('span', { class: 'call-name' }, plain(caller.ref.sym)), el('span', { class: 'call-place' }, `${shortFile(caller.ref.path)}${line ? `:${line}` : ''}`),
      caller.through ? el('span', { class: 'call-through', title: 'This call may run a different class that overrides the same method' }, `through ${plain(caller.through.sym)}`) : null);
  }
}
function noCallers() {
  return el('p', { class: 'udim' }, 'Nothing here calls it directly. It may still be called by a framework, through an interface it does not name as a base, through a value whose type is not known, or after being passed along as a value.');
}
function markArrival(hit, { side, pin }) {
  hit.scene.el.querySelectorAll('.arrived').forEach((e) => e.classList.remove('arrived'));
  for (const label of argumentLabels(hit.v.el, side, pin)) label.classList.add('arrived');
}
function argumentLabels(node, side, pin) {
  const own = (selector) => [...node.querySelectorAll(selector)].filter((e) => e.closest('.node') === node);
  if (side === 'out') return own('[data-pin^="out:"]');
  if (!pin) return [];
  const passes = (name) => name === pin || name.startsWith(`${pin} `);
  const labels = own('[data-argument]').filter((e) => passes(e.dataset.argument));
  return labels.length ? labels : own('[data-pin^="in:"]').filter((e) => passes(e.dataset.pin.slice('in:'.length)));
}
function closePopovers() { document.querySelectorAll('.popover').forEach((p) => p.remove()); }
