import { KIND_ORDER, isTestPath, net } from '../core/data.js';
import { el } from '../core/dom.js';
import { diffBadge, moduleFileName, netLabel, refOf } from './boxes.js';
const LIBRARIES = 'libraries';
const DETAIL_ROWS = 80;
const LINKS_OPEN_AT_FIRST = 12;
const LINK_FOLDS = new Map();
let linkFoldsFor = null;
export function linkSections(ex, n, actions) {
  if (linkFoldsFor !== n.id) { LINK_FOLDS.clear(); linkFoldsFor = n.id; }
  const { usedBy, uses } = linksAcross(n);
  linkSection(ex, 'Used by', usedBy, actions);
  linkSection(ex, 'Uses', uses, actions);
}
function linksAcross(n) {
  const N = net();
  const inside = (id) => N.chain(id).includes(n);
  const usedBy = new Map(), uses = new Map();
  for (const e of N.edges) {
    const from = inside(e.from), to = inside(e.to);
    if (from && !to) addLink(uses, e.to, e);
    else if (to && !from) addLink(usedBy, e.from, e);
  }
  return { usedBy, uses };
}
function addLink(links, id, edge) {
  if (!links.has(id)) links.set(id, { kinds: new Set(), changes: new Set() });
  const link = links.get(id);
  edge.kinds.forEach((k) => link.kinds.add(k));
  link.changes.add(edge.diff || 'same');
}
function linkChange(link) {
  if (link.changes.size === 1 && link.changes.has('removed')) return 'removed';
  return link.changes.has('added') && !link.changes.has('same') && !link.changes.has('modified') ? 'added' : null;
}
function linkSection(ex, title, links, actions) {
  const current = [...links.values()].filter((link) => linkChange(link) !== 'removed').length;
  const removed = links.size - current;
  ex.append(el('div', { class: 'kind' }, title, current ? el('span', { class: 'link-count' }, ` ${current}`) : null, removed ? el('span', { class: 'link-count link-gone' }, ` · ${removed} removed`) : null));
  if (!links.size) { ex.append(el('p', { class: 'udim' }, 'Nothing outside it.')); return; }
  const shelves = linkShelves(links);
  const box = el('div', { class: 'links link-list' });
  const fold = { open: openLinkFiles(title, shelves), toggle: (id) => { if (!fold.open.delete(id)) fold.open.add(id); draw(); } };
  const draw = () => box.replaceChildren(...shelves.flatMap((shelf) => shelfEls(shelf, fold, actions)));
  draw();
  if (actions.hoverLink) box.addEventListener('mouseleave', () => actions.hoverLink(null));
  ex.append(box);
}
function linkShelves(links) {
  const N = net();
  const shelves = new Map();
  for (const [id, link] of links) {
    const home = homeOf(N.chain(id));
    const where = shelfOf(home);
    if (!shelves.has(where.key)) shelves.set(where.key, { ...where, files: new Map() });
    const files = shelves.get(where.key).files;
    if (!files.has(home.id)) files.set(home.id, { home, ends: [] });
    files.get(home.id).ends.push({ node: N.nodes.get(id), kinds: link.kinds, change: linkChange(link), label: endLabel(N.chain(id), home) });
  }
  return [...shelves.values()].sort((a, b) => a.rank - b.rank || a.label.localeCompare(b.label)).map((shelf) => ({
    ...shelf,
    files: [...shelf.files.values()].sort((a, b) => a.home.name.localeCompare(b.home.name)).map((file) => ({ ...file, ends: file.ends.sort((a, b) => a.label.localeCompare(b.label)) })),
  }));
}
function homeOf(chain) {
  return chain.find((x) => x.kind === 'module' || x.kind === 'libmodule') || chain.find((x) => x.kind === 'library') || chain[chain.length - 1];
}
function shelfOf(home) {
  if (home.kind === 'libmodule' || home.kind === 'library') {
    const library = home.kind === 'library' ? home : home.parent;
    return { key: library.id, label: library.name, rank: 2 };
  }
  const path = home.kind === 'module' ? home.path : home.id.slice(home.id.indexOf(':') + 1);
  const folder = path.includes('/') ? path.slice(0, path.lastIndexOf('/') + 1) : '';
  return { key: `dir:${folder}`, label: folder || `${net().root.name}/`, rank: isTestPath(path) ? 1 : 0 };
}
function endLabel(chain, home) {
  const below = chain.slice(chain.indexOf(home) + 1);
  if (!below.length) return home.kind === 'library' ? 'the library itself' : 'the module itself';
  return below.map(stepName).join('.');
}
function openLinkFiles(title, shelves) {
  if (!LINK_FOLDS.has(title)) LINK_FOLDS.set(title, firstOpenFiles(shelves));
  return LINK_FOLDS.get(title);
}
function firstOpenFiles(shelves) {
  const files = shelves.flatMap((shelf) => shelf.files);
  const open = new Set();
  let visible = files.length;
  for (const file of files) {
    if (visible + file.ends.length > LINKS_OPEN_AT_FIRST) break;
    open.add(file.home.id);
    visible += file.ends.length;
  }
  return open;
}
function shelfEls(shelf, fold, actions) {
  return [el('div', { class: 'link-shelf' }, breakable(shelf.label)), ...shelf.files.flatMap((file) => fileEls(file, fold, actions))];
}
function fileEls(file, fold, actions) {
  const { home, ends } = file;
  const isOpen = fold.open.has(home.id);
  const toggle = () => fold.toggle(home.id);
  const current = ends.filter((end) => end.change !== 'removed').length;
  const change = current ? (ends.every((end) => end.change === 'added') ? 'added' : null) : 'removed';
  const row = el('div', { class: `link-file${change ? ` link-${change}` : ''}` },
    el('button', { class: 'link-chev', title: isOpen ? 'Collapse' : 'Expand', onclick: toggle }, isOpen ? '▾' : '▸'),
    el('button', { class: 'link-file-name', title: actions.linkTo ? `Show the links to ${home.name}` : `Show ${home.name} on the map`, onclick: () => (actions.linkTo ? actions.linkTo(home.id) : actions.show(home.id)) }, breakable(home.name)),
    el('span', { class: 'link-count' }, current || ends.length));
  hoverable(row, home.id, actions);
  return isOpen ? [row, ...ends.map((end) => endEl(end, actions))] : [row];
}
function endEl(end, actions) {
  const note = end.change ? ` (${end.change === 'removed' ? 'no longer linked' : 'new link'})` : '';
  const row = el('div', { class: `link-end-row${end.change ? ` link-${end.change}` : ''}` },
    el('span', { class: 'link-bullet', 'aria-hidden': 'true' }, end.change === 'removed' ? '−' : end.change === 'added' ? '+' : '•'),
    el('button', { class: 'link-end', title: [...end.kinds].join(', ') + note, onclick: () => (actions.linkTo ? actions.linkTo(end.node.id) : followLink(end.node, actions)) }, breakable(end.label)));
  hoverable(row, end.node.id, actions);
  return row;
}
function hoverable(row, id, actions) {
  if (!actions.hoverLink) return;
  row.dataset.link = id;
  row.addEventListener('mouseenter', () => actions.hoverLink(id));
}
export function linkDetails(ex, pairs, actions) {
  ex.append(el('div', { class: 'kind' }, pairs.length > 1 ? `${pairs.length} connections` : 'Connection'));
  for (const { a, b } of pairs) detailSection(ex, a, b, actions);
}
function detailSection(ex, first, second, actions) {
  const between = edgesBetween(first, second);
  const backwards = between.filter((e) => contains(second, e.from)).length * 2 > between.length;
  const [a, b] = backwards ? [second, first] : [first, second];
  const atoms = between.sort((p, q) => Number(contains(b, p.from)) - Number(contains(b, q.from)));
  const end = (id) => el('button', { class: 'link-node', title: `Show ${netLabel(id)} on the map`, onclick: () => actions.show(id) }, breakable(id === LIBRARIES ? 'libraries' : netLabel(id)));
  ex.append(el('h2', { class: 'link-title' }, end(a), el('span', { class: 'udim' }, ' → '), end(b)));
  const back = atoms.filter((e) => contains(b, e.from)).length;
  ex.append(el('p', {}, dependencies(atoms.length - back), back ? ` · ${back} the other way` : ''));
  const rows = el('div', { class: 'link-atoms' });
  for (const e of atoms.slice(0, DETAIL_ROWS)) {
    const kinds = [...e.kinds].sort((p, q) => KIND_ORDER.indexOf(p) - KIND_ORDER.indexOf(q));
    rows.append(atomEnd(e.from, actions), el('span', { class: 'udim' }, '→'), atomEnd(e.to, actions), el('span', { class: 'edge-kind', style: `color:var(--rel-${kinds[0]})` }, diffBadge(e.diff), kinds.join(' · ')));
  }
  ex.append(rows);
  if (atoms.length > DETAIL_ROWS) ex.append(el('p', { class: 'udim' }, `and ${atoms.length - DETAIL_ROWS} more`));
}
function dependencies(count) { return `${count} ${count === 1 ? 'dependency' : 'dependencies'}`; }
function atomEnd(id, actions) {
  const node = net().nodes.get(id);
  const home = node ? homeOf(net().chain(id)) : null;
  const label = home && home.id !== id ? `${home.kind === 'module' ? moduleFileName(home) : home.name} › ${netLabel(id)}` : netLabel(id);
  return el('button', { class: 'link-end', title: node && node.sym && node.sym.kind === 'function' ? 'Open its blueprint' : 'Show it on the map', onclick: () => node && followLink(node, actions) }, breakable(label));
}
function edgesBetween(a, b) {
  return net().edges.filter((e) => (contains(a, e.from) && contains(b, e.to)) || (contains(b, e.from) && contains(a, e.to)));
}
function contains(outer, id) {
  if (outer === LIBRARIES) { const chain = net().chain(id); return Boolean(chain[1] && chain[1].kind === 'library'); }
  return net().contains(outer, id);
}
function breakable(text) {
  return text.split(/(?<=[/._])|(?<=[a-z0-9])(?=[A-Z])/).flatMap((part, i) => (i ? [el('wbr'), part] : [part]));
}
function stepName(step) {
  return step.kind === 'function' || step.kind === 'method' ? `${step.name}()` : step.name;
}
function followLink(node, actions) {
  if (node.sym && node.sym.kind === 'function') actions.go(refOf(node.sym));
  else actions.show(node.id);
}
