import { DIFF, lookup, net } from '../core/data.js';
import { startFolded } from '../map/focus.js';
import { LIBRARIES } from '../map/packages.js';
import { ViewStore } from './store.js';
class Trail {
  constructor(start, store) {
    this.start = start;
    this.store = store;
    this.entries = [start];
    this.ahead = [];
  }
  get current() { return this.entries[this.entries.length - 1]; }
  get canGoBack() { return this.entries.length > 1; }
  get canGoForward() { return this.ahead.length > 0; }
  get selected() { return this.store.selected; }
  set selected(value) {
    this.store.selected = value;
    this.store.link = null;
  }
  selectedId() { return typeof this.selected === 'string' ? this.selected : null; }
  push(entry, selected = null) {
    this.entries.push(entry);
    this.ahead = [];
    this.selected = selected;
  }
  back() {
    if (!this.canGoBack) return false;
    this.ahead.push(this.entries.pop());
    this.selected = null;
    return true;
  }
  forward() {
    if (!this.canGoForward) return false;
    this.entries.push(this.ahead.pop());
    this.selected = null;
    return true;
  }
}
export function startingTrail(saved) {
  const store = startingStore(saved && saved.state);
  const focus = firstChangeFocus(store.folded);
  const trail = new Trail({ view: 'net', focus: focus ? focus.id : null }, store);
  const restored = saved && restoredEntry(saved.entry);
  if (restored) {
    trail.entries.push(restored);
    if (typeof saved.selected === 'string' && net().nodes.has(saved.selected)) trail.selected = saved.selected;
  }
  return { trail, store, restored };
}
function startingStore(state) {
  const known = (id) => typeof id === 'string' && net().allIds.has(id);
  if (!state || !Array.isArray(state.folded)) return new ViewStore({ folded: startFolded() });
  return new ViewStore({
    folded: new Set(state.folded.filter((id) => id === LIBRARIES || known(id))),
    open: new Set(Array.isArray(state.open) ? state.open.filter(known) : []),
    watched: known(state.watched) ? state.watched : null,
  });
}
function firstChangeFocus(folded) {
  const firstChange = DIFF && Object.keys(DIFF.files).sort()[0];
  if (!firstChange) return null;
  const chain = net().chain(`mod:${firstChange}`).slice(1);
  const hidden = chain.findIndex((n) => folded.has(n.id));
  return hidden < 0 ? chain[chain.length - 1] : chain[hidden];
}
function restoredEntry(entry) {
  if (!entry || typeof entry !== 'object') return null;
  const restore = RESTORERS.get(entry.view);
  return restore ? restore(entry) : null;
}
const RESTORERS = new Map([['fn', restoredFunction], ['net', restoredMap]]);
function restoredFunction(entry) {
  const named = typeof entry.path === 'string' && typeof entry.sym === 'string';
  const sym = named ? lookup({ path: entry.path, sym: entry.sym }) : null;
  return sym && sym.kind === 'function' ? { view: 'fn', path: entry.path, sym: entry.sym, open: new Set(Array.isArray(entry.open) ? entry.open : []), standIns: restoredStandIns(entry.standIns) } : null;
}
function restoredStandIns(saved) {
  return new Map(Array.isArray(saved) ? saved.filter((pair) => Array.isArray(pair) && lookup(pair[1])) : []);
}
function restoredMap(entry) {
  const known = typeof entry.focus === 'string' && net().allIds.has(entry.focus);
  return { view: 'net', focus: known ? entry.focus : null };
}
