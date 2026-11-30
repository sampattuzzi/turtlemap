import { renderCommentList } from '../comments/list.js';
import { openThreads } from '../comments/store.js';
import { DIFF, FILES, OVERVIEW, lookup, net, symbolId } from '../core/data.js';
import { baseName, el } from '../core/dom.js';
import { fileDiff, fileUnits, folderDiff, seenBox, seenCount, seenMark, seenState, symbolDiff, symbolUnits, unitsUnder } from '../core/review.js';
import { SETTINGS_KEY } from '../core/settings.js';
import { DIFF_WORD, diffBadge, eyeButton, plural, refOf } from '../map/boxes.js';
const SIDE_TAB_KEY = `${SETTINGS_KEY}-side-tab`;
let SIDE_TAB = (() => { try { return localStorage.getItem(SIDE_TAB_KEY) || 'changes'; } catch (e) { return 'changes'; } })();
let SIDE_SHOWN = null;
export function renderSide(left, place) {
  const { activeId } = place;
  const scroll = left.scrollTop;
  left.innerHTML = '';
  const redraw = () => renderSide(left, place);
  const tab = SIDE_TAB === 'changes' && !DIFF ? 'files' : SIDE_TAB;
  const pick = (name) => { SIDE_TAB = name; try { localStorage.setItem(SIDE_TAB_KEY, name); } catch (e) {} left.scrollTop = 0; redraw(); };
  const tabButton = (name, label, title, count) => el('button', { class: `side-tab ${tab === name ? 'on' : ''}`, role: 'tab', 'aria-selected': String(tab === name), title, onclick: () => pick(name) }, label, count != null ? el('small', {}, count) : null);
  const all = DIFF ? Object.keys(DIFF.files).flatMap(fileUnits) : [];
  const openCount = openThreads().length;
  left.append(el('div', { class: 'side-tabs', role: 'tablist' },
    tabButton('files', 'Files', 'Every file in the project'),
    DIFF ? tabButton('changes', 'Changes', `${seenCount(all)} of ${all.length} changes seen`, `${seenCount(all)}/${all.length}`) : null,
    tabButton('comments', 'Comments', `${plural(openCount, 'open comment')}`, openCount || null)));
  if (tab === 'changes') renderChanges(left, place);
  else if (tab === 'comments') renderCommentList(left);
  else renderFiles(left, place);
  markActive(left, activeId);
  left.scrollTop = scroll;
  const shown = `${tab}|${activeId}`;
  if (shown !== SIDE_SHOWN) { SIDE_SHOWN = shown; const active = left.querySelector('.tree-row.active'); if (active) active.scrollIntoView({ block: 'nearest' }); }
}
function markActive(left, activeId) {
  if (!activeId || !net().nodes.has(activeId)) return;
  const rows = new Map([...left.querySelectorAll('.tree-row[data-id]')].map((row) => [row.dataset.id, row]));
  const nearest = [...net().chain(activeId)].reverse().find((n) => rows.has(n.id));
  if (!nearest) return;
  const row = rows.get(nearest.id);
  row.classList.add('active');
  row.querySelector('.tree-item').classList.add('active');
}
function renderFiles(left, here) {
  left.append(el('h3', {}, OVERVIEW ? OVERVIEW.name : 'Files'));
  const tree = new FileTree(here);
  tree.draw(pathTree(Object.keys(FILES)), '', 0);
  left.append(tree.box);
}
function treeRow({ id, depth, chevron, onChevron, eye, label, itemClass = '', title, onClick }) {
  return el('div', { class: 'tree-row', 'data-id': id, style: `padding-left:${8 + depth * 14}px` },
    chevron == null ? el('span', { class: 'chev' }) : el('button', { class: 'chev', title: chevron ? 'Collapse' : 'Expand', onclick: onChevron }, chevron ? '▾' : '▸'),
    el('button', { class: `tree-item${itemClass}`, title, onclick: onClick }, ...label),
    eye);
}
class FileTree {
  constructor({ onPick, store, filter }) {
    Object.assign(this, { onPick, store, filter });
    this.box = el('div', { class: 'tree' });
  }
  shows(id) {
    const node = net().nodes.get(id);
    return !this.filter || Boolean(node && this.filter.visible(node));
  }
  eye(id) { return net().nodes.has(id) ? eyeButton(id, this.store.watched, (x) => this.store.watch(x)) : null; }
  chevron(id) {
    const node = net().nodes.get(id);
    return node && node.children.length ? this.store.isOpen(id) : null;
  }
  draw(node, prefix, depth) {
    for (const name of Object.keys(node.dirs).sort()) this.folder(node.dirs[name], name, prefix ? `${prefix}/${name}` : name, depth);
    for (const path of [...node.files].sort()) this.file(path, depth);
  }
  folder(inner, name, full, depth) {
    const id = `pkg:${full}`;
    if (!this.shows(id)) return;
    const state = folderDiff(full), open = this.chevron(id);
    this.box.append(treeRow({ id, depth, chevron: open, onChevron: () => this.store.toggle(id), eye: this.eye(id), label: [`${name}/`, diffBadge(state)], itemClass: ` folder${state ? ` diff-${state}` : ''}`, title: `Show ${full}/ on the map`, onClick: () => this.onPick({ folder: full }) }));
    if (open) this.draw(inner, full, depth + 1);
  }
  file(path, depth) {
    const id = `mod:${path}`;
    if (!this.shows(id)) return;
    const state = fileDiff(path), open = this.chevron(id);
    this.box.append(treeRow({ id, depth, chevron: open, onChevron: () => this.store.toggle(id), eye: this.eye(id), label: [baseName(path), seenMark(fileUnits(path)), diffBadge(state)], itemClass: state ? ` diff-${state}` : '', title: state ? `${path} (${DIFF_WORD[state]})` : path, onClick: () => this.onPick({ path, sym: null }) }));
    if (open) this.symbols(net().nodes.get(id), depth + 1);
  }
  symbols(parent, depth) {
    for (const n of parent.children) {
      if (this.filter && !this.filter.visible(n)) continue;
      const callable = n.sym && n.sym.kind === 'function';
      const state = n.sym ? symbolDiff(refOf(n.sym)) || n.diff : n.diff;
      const open = n.kind === 'class' ? this.chevron(n.id) : null;
      const label = [el('span', { class: 'dot', style: `background:var(${SYMBOL_COLOURS[n.kind] || '--h-var'})` }), el('span', { class: 'label' }, callable ? `${n.name}()` : n.name), n.sym ? seenMark(symbolUnits(refOf(n.sym))) : null, diffBadge(state)];
      const title = callable ? `Open ${n.name}() as a blueprint` : `Show ${n.name} on the map`;
      this.box.append(treeRow({ id: n.id, depth, chevron: open, onChevron: () => this.store.toggle(n.id), eye: n.kind === 'class' ? this.eye(n.id) : null, label, itemClass: state ? ` diff-${state}` : '', title, onClick: () => this.onPick(callable ? refOf(n.sym) : { id: n.id }) }));
      if (open) this.symbols(n, depth + 1);
    }
  }
}
const SYMBOL_COLOURS = { class: '--h-make', function: '--h-call', method: '--h-method', constant: '--h-var', field: '--h-var', member: '--h-enum', typevar: '--h-lit' };
function pathTree(paths) {
  const root = { dirs: {}, files: [] };
  for (const path of paths) {
    let node = root;
    for (const part of path.split('/').slice(0, -1)) node = node.dirs[part] = node.dirs[part] || { dirs: {}, files: [] };
    node.files.push(path);
  }
  return root;
}
function reviewRow({ id, depth, units, what, chevron, onChevron, label, onClick, state, title, eye }) {
  const seen = seenState(units) === 'all';
  return el('div', { class: `tree-row${seen ? ' seen' : ''}`, 'data-id': id || null, style: `padding-left:${8 + depth * 14}px` },
    chevron ? el('button', { class: 'chev', title: chevron === '▾' ? 'Collapse' : 'Expand', onclick: onChevron }, chevron) : el('span', { class: 'chev' }),
    seenBox(units, what),
    el('button', { class: `tree-item${state ? ` diff-${state}` : ''}`, title: title || what, onclick: onClick }, ...label, units.length > 1 ? el('span', { class: 'count' }, `${seenCount(units)}/${units.length}`) : null, diffBadge(state)),
    eye || null);
}
function renderChanges(left, here) {
  const paths = Object.keys(DIFF.files).sort();
  const all = paths.flatMap(fileUnits);
  const done = seenCount(all);
  left.append(el('div', { class: 'review-progress' },
    el('div', { class: 'review-bar' }, el('span', { style: `width:${all.length ? (100 * done) / all.length : 0}%` })),
    el('span', {}, all.length ? `${done} of ${all.length} changes seen` : 'Nothing changed')));
  const tree = new ChangeTree(here);
  tree.draw(pathTree(paths), '', 0);
  left.append(tree.box);
}
class ChangeTree {
  constructor({ onPick, store, filter }) {
    Object.assign(this, { onPick, store, filter });
    this.box = el('div', { class: 'tree' });
  }
  shows(id) {
    const node = net().nodes.get(id);
    return !this.filter || Boolean(node && this.filter.visible(node));
  }
  eye(id) { return net().nodes.has(id) ? eyeButton(id, this.store.watched, (x) => this.store.watch(x)) : null; }
  draw(node, prefix, depth) {
    for (const first of Object.keys(node.dirs).sort()) this.folder(node, first, prefix, depth);
    for (const path of node.files) this.file(path, depth);
  }
  folder(node, first, prefix, depth) {
    let name = first, full = prefix ? `${prefix}/${first}` : first, inner = node.dirs[first];
    while (!inner.files.length && Object.keys(inner.dirs).length === 1) { const only = Object.keys(inner.dirs)[0]; name += `/${only}`; full += `/${only}`; inner = inner.dirs[only]; }
    const id = `pkg:${full}`;
    if (!this.shows(id)) return;
    const isOpen = this.store.isOpen(id);
    const toggle = () => this.store.toggle(id);
    this.box.append(reviewRow({ id, depth, units: unitsUnder(full), what: `everything in ${full}/`, chevron: isOpen ? '▾' : '▸', onChevron: toggle, label: [el('span', { class: 'label folder-name' }, `${name}/`)], onClick: () => this.onPick({ folder: full }), title: `Show ${full}/ on the map`, eye: this.eye(id) }));
    if (isOpen) this.draw(inner, full, depth + 1);
  }
  file(path, depth) {
    const id = `mod:${path}`;
    if (!this.shows(id)) return;
    const units = fileUnits(path);
    const isOpen = this.store.isOpen(id);
    const info = DIFF.files[path];
    this.box.append(reviewRow({ id, depth, units, what: baseName(path), chevron: isOpen ? '▾' : '▸', onChevron: () => this.store.toggle(id), label: [el('span', { class: 'label' }, baseName(path))], onClick: () => this.onPick({ path, sym: null }), state: info.status, title: info.oldPath ? `${path} (renamed from ${info.oldPath})` : path, eye: this.eye(id) }));
    if (isOpen) this.units(path, units, depth + 1);
  }
  units(path, units, depth) {
    const emitted = new Set();
    for (const unit of units) {
      if (!unit.owner) { this.box.append(this.unitRow(path, unit, depth)); continue; }
      if (emitted.has(unit.owner)) continue;
      emitted.add(unit.owner);
      const members = units.filter((u) => u.owner === unit.owner);
      const owner = { path, sym: unit.owner };
      const id = `cls:${path}:${unit.owner}`, isOpen = this.store.isOpen(id);
      this.box.append(reviewRow({ id, depth, units: members, what: `class ${unit.owner}`, chevron: isOpen ? '▾' : '▸', onChevron: () => this.store.toggle(id), label: [el('span', { class: 'dot', style: 'background:var(--h-make)' }), el('span', { class: 'label' }, unit.owner)], onClick: () => this.onPick(owner), state: symbolDiff(owner) || unit.diff, eye: this.eye(id) }));
      if (isOpen) for (const member of members) this.box.append(this.unitRow(path, member, depth + 1));
    }
  }
  unitRow(path, unit, depth) {
    const plainText = unit.kind === 'top' || unit.kind === 'body';
    const name = unit.kind === 'top' ? 'Module-level code' : unit.kind === 'body' ? 'Class body' : unit.owner ? unit.qual.slice(unit.owner.length + 1) : unit.qual;
    const target = { path, sym: unit.kind === 'top' ? null : unit.kind === 'body' ? unit.owner : unit.qual };
    const dot = plainText ? null : el('span', { class: 'dot', style: `background:var(${unit.owner ? '--h-method' : '--h-call'})` });
    return reviewRow({ id: plainText ? null : symbolId(target), depth, units: [unit], what: plainText ? `${name.toLowerCase()} of ${unit.owner || baseName(path)}` : name, label: [dot, el('span', { class: `label${plainText ? ' unit-note' : ''}` }, name)], onClick: () => this.onPick(target), state: unit.diff });
  }
}
export function crumbsFor(crumbs, path, sym, onPick, extra) {
  crumbs.innerHTML = '';
  if (!path) { crumbs.append(el('span', { class: 'here' }, OVERVIEW ? OVERVIEW.name : '')); if (extra) crumbs.append(extra); return; }
  if (path.includes('/')) crumbs.append(el('span', {}, path.split('/').slice(-3, -1).join('/') + '/'));
  crumbs.append(el('button', { onclick: () => onPick({ path, sym: null }) }, baseName(path)));
  if (sym) { const s = lookup({ path, sym }); if (s && s.owner) crumbs.append(el('span', {}, '›'), el('button', { onclick: () => onPick({ path, sym: s.owner }) }, s.owner)); crumbs.append(el('span', {}, '›'), el('span', { class: 'here' }, s ? s.name : sym)); }
  if (extra) crumbs.append(extra);
}
