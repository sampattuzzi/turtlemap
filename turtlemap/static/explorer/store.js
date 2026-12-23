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
  collapseInside(id, keep = null) {
    const kept = (inner) => keep && net().contains(keep, inner);
    for (const inner of [...this.open]) if (inner !== id && net().contains(id, inner) && !kept(inner)) this.open.delete(inner);
    const node = net().nodes.get(id);
    if (node) for (const child of node.children) if (child.kind === 'package' && child.id !== keep) this.folded.add(child.id);
  }
  reveal(ids) {
    const before = this.shape();
    for (const id of ids) this.openTowards(id);
    return this.shape() !== before;
  }
  expand(id) {
    if (id === LIBRARIES) { this.folded.delete(LIBRARIES); return; }
    this.openTowards(id);
    this.unshut(net().nodes.get(id));
  }
  openTowards(id) {
    const chain = net().chain(id).slice(1);
    const hidden = chain.findIndex((n) => this.isShut(n));
    if (hidden < 0) return;
    for (let i = hidden; i < chain.length - 1; i++) {
      this.collapseInside(chain[i].id, chain[i + 1].id);
      this.unshut(chain[i]);
    }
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
