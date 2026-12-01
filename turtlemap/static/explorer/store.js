import { net } from '../core/data.js';
import { relatedTo } from '../map/focus.js';
import { LIBRARIES } from '../map/packages.js';
const OPENABLE = new Set(['module', 'class']);
export class ViewStore {
  constructor({ folded, open = new Set(), watched = null }) {
    this.folded = folded;
    this.open = open;
    this.watched = watched;
    this.lines = new Set();
    this.selected = null;
    this.link = null;
    this.listeners = new Set();
  }
  subscribe(listener) {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }
  isOpen(id) {
    if (id === LIBRARIES) return !this.folded.has(LIBRARIES);
    return net().nodes.has(id) && !net().chain(id).slice(1).some((n) => this.isShut(n));
  }
  isShut(n) { return this.folded.has(n.id) || (OPENABLE.has(n.kind) && !this.open.has(n.id)); }
  filter() { return relatedTo(this.watched); }
  toggle(id) {
    const node = id === LIBRARIES ? { id, kind: 'package' } : net().nodes.get(id);
    if (!node) return;
    if (this.isOpen(id)) this.shut(node);
    else {
      this.expand(id);
      this.collapseInside(id);
    }
    this.changed('layout', id);
  }
  collapseInside(id) {
    for (const inner of [...this.open]) if (inner !== id && net().contains(id, inner)) this.open.delete(inner);
  }
  reveal(ids) {
    const before = this.shape();
    for (const id of ids) for (const n of net().chain(id).slice(1, -1)) this.unshut(n);
    return this.shape() !== before;
  }
  expand(id) {
    if (id === LIBRARIES) { this.folded.delete(LIBRARIES); return; }
    for (const n of net().chain(id).slice(1)) this.unshut(n);
  }
  shut(node) {
    if (OPENABLE.has(node.kind)) this.open.delete(node.id); else this.folded.add(node.id);
  }
  unshut(n) {
    this.folded.delete(n.id);
    if (OPENABLE.has(n.kind)) this.open.add(n.id);
  }
  watch(id) {
    this.watched = this.watched === id ? null : id;
    this.changed('layout', id);
  }
  select(id) {
    this.selected = id;
    this.link = null;
    this.changed('selection', id);
  }
  selectLink(a, b) {
    this.link = { a, b };
    this.changed('selection', a);
  }
  toggleLines(key) {
    if (!this.lines.delete(key)) this.lines.add(key);
    this.changed('code', key);
  }
  changed(what, id) { for (const listener of [...this.listeners]) listener({ what, id }); }
  shape() { return `${[...this.folded].sort()}|${[...this.open].sort()}`; }
  saved() { return { folded: [...this.folded], open: [...this.open], watched: this.watched }; }
}
