import { DIFF, OVERVIEW, net } from '../core/data.js';
import { el, speak } from '../core/dom.js';
import { codePainter } from '../core/highlight.js';
import { ensureOutline, outlineFor } from '../core/project.js';
import { fileDiff } from '../core/review.js';
import { linkDetails, linkSections } from './links.js';
import { DIFF_SIGN, DIFF_WORD, diffBadge, netLabel, plural, refOf, summaryOf } from './boxes.js';
function moduleOf(id) { const c = net().chain(id); const m = c.find((n) => n.kind === 'module' || n.kind === 'libmodule'); return m ? m.name : null; }
const PANEL_MODULES = 30;
let refreshTimer = null;
function refreshSoon(refresh) {
  if (!refresh || refreshTimer) return;
  refreshTimer = setTimeout(() => { refreshTimer = null; refresh(); }, 60);
}
function foldedRows(effective, lines, refresh) {
  const N = net();
  const outline = new OutlineRows(N, effective, lines);
  const open = [...N.nodes.values()].filter((n) => n.kind === 'module' && effective.has(n.id));
  for (const m of open.slice(0, PANEL_MODULES)) {
    outline.rows.push({ banner: true, text: m.path, id: m.id, diff: fileDiff(m.path) });
    const ol = outlineFor(m.path);
    if (!ol) { outline.rows.push({ text: '    reading…', dim: true }); ensureOutline(m.path).then(() => refreshSoon(refresh), () => {}); continue; }
    for (const it of ol) outline.add(it, m.path, null);
  }
  if (open.length > PANEL_MODULES) outline.rows.push({ text: `    … and ${open.length - PANEL_MODULES} more open modules.`, dim: true });
  return outline.rows;
}
const ITEM_FOLDS = new Map([
  ['imports', (it) => (it.count > 1 ? `+${it.count - 1} more imports` : null)],
  ['doc', (it) => (it.multi ? 'docstring' : null)],
  ['stmt', (it) => (it.multi ? '⋯' : null)],
]);
class OutlineRows {
  constructor(N, effective, lines) {
    this.N = N;
    this.effective = effective;
    this.lines = lines;
    this.rows = [];
  }
  add(it, path, cls) {
    const qual = cls ? `${cls}.${it.name}` : it.name;
    const diff = it.diff || null;
    for (const [no, text] of it.decorators || []) this.rows.push({ no, text, diff, path });
    const fold = ITEM_FOLDS.get(it.kind);
    if (fold) this.folded(it, fold(it), diff, path);
    else if (it.kind === 'def') this.def(it, path, cls ? `m:${path}:${qual}` : `fn:${path}:${qual}`, diff);
    else if (it.kind === 'class') this.cls(it, path, qual, diff);
  }
  folded(it, fold, diff, path) {
    const more = it.more || [];
    if (!more.length) { this.rows.push({ no: it.no, text: it.text, fold, diff, path }); return; }
    const key = `${path}:${it.no}`, open = this.lines.has(key);
    this.rows.push({ no: it.no, text: it.text, fold: open ? 'unfolded' : fold || '⋯', lines: key, diff, path });
    if (open) for (const [no, text] of more) this.rows.push({ no, text, diff, path });
  }
  def(it, path, id, diff) {
    this.rows.push({ no: it.no, text: it.text, fold: 'body', id: this.known(id), def: true, diff, path });
  }
  cls(it, path, qual, diff) {
    const id = `cls:${path}:${qual}`;
    const open = this.effective.has(id);
    this.rows.push({ no: it.no, text: it.text, fold: open ? null : 'body', id: this.known(id), cls: true, open, diff, path });
    if (open) for (const b of it.body) this.add(b, path, qual);
  }
  known(id) {
    return this.N.nodes.has(id) ? id : null;
  }
}
export function netPanel(container, here, ctx) {
  const { selected: selId, link, shown: effective, lines } = here;
  container.querySelectorAll(':scope > :not(.resize-bar)').forEach((c) => c.remove());
  const ex = el('div', { class: 'explain' });
  const panel = el('div', { class: 'code-panel' }, ex);
  container.append(panel);
  const n = selId ? net().nodes.get(selId) : null;
  if (link) linkDetails(ex, [link], ctx);
  else if (n) explainMapNode(ex, n, selId, ctx);
  else if (DIFF) explainComparison(ex, ctx);
  else explainFoldedCode(ex);
  const cv = el('div', { class: 'code-view folded' });
  const paint = codePainter();
  for (const r of foldedRows(effective, lines, ctx.refresh)) cv.append(foldedRowEl(r, selId, ctx, effective, paint));
  panel.append(cv);
  const hl = cv.querySelector('.hl'); if (hl) requestAnimationFrame(() => hl.scrollIntoView({ block: 'nearest' }));
}
function explainMapNode(ex, n, selId, ctx) {
  const what = n.children.length ? summaryOf(n) : n.sym && n.sym.params ? `${n.sym.params.filter((p) => p[0] !== 'self').length} parameters` : n.type ? n.type.label : '';
  const text = `${netLabel(selId)}. ${n.kind}${moduleOf(selId) ? ` in ${moduleOf(selId)}` : ''}. ${what}.`;
  ex.append(el('div', { class: 'kind' }, n.kind), el('h2', {}, netLabel(selId)), el('p', {}, what));
  ex.append(el('div', { class: 'actions' }, el('button', { class: 'btn small', onclick: () => speak(text) }, '🔊 Read aloud')));
  linkSections(ex, n, ctx);
}
function explainComparison(ex, ctx) {
  const c = DIFF.counts;
  const files = Object.entries(DIFF.files);
  ex.append(el('div', { class: 'kind' }, 'Comparing'), el('h2', {}, DIFF.spec),
    el('p', {}, `${DIFF.headLabel} against ${DIFF.baseLabel}: ${plural(files.length, 'source file')} changed (${c.added} added, ${c.removed} removed, ${c.modified} changed).`));
  const list = el('div', { class: 'diff-files' }, files.slice(0, 60).map(([path, info]) => el('button', { class: `diff-file diff-${info.status}`, title: info.oldPath ? `renamed from ${info.oldPath}` : DIFF_WORD[info.status], onclick: () => ctx.go({ path, sym: null }) }, diffBadge(info.status), el('span', {}, path))));
  if (files.length > 60) list.append(el('span', { class: 'udim' }, `and ${files.length - 60} more`));
  ex.append(list);
}
function explainFoldedCode(ex) {
  ex.append(el('div', { class: 'kind' }, 'Code'), el('h2', {}, 'Pick a module'));
  ex.append(el('p', {}, 'Click a module on the map to read its code here, folded to its classes and functions. Click a class line to unfold it. Click a def line to open its dataflow view.'));
  if (OVERVIEW) ex.append(el('p', { style: 'color:var(--fg-dim);font-size:0.9em' }, `${OVERVIEW.root} · ${plural(OVERVIEW.modules.length, 'module')}${OVERVIEW.failures && OVERVIEW.failures.length ? ` · ${OVERVIEW.failures.length} could not be read` : ''}`));
}
function foldedRowEl(r, selId, ctx, effective, paint) {
  const located = r.path && r.no && r.diff !== 'removed';
  const row = el('div', { class: foldedRowClass(r, selId), 'data-id': r.id || null, 'data-lines': r.lines || null, 'data-path': located ? r.path : null, 'data-line': located ? r.no : null, title: r.diff ? DIFF_WORD[r.diff] : r.lines ? 'Click to unfold or fold' : null },
    el('span', { class: 'no' }, foldedRowNumber(r, effective)),
    DIFF ? el('span', { class: 'sign' }, r.diff ? DIFF_SIGN[r.diff] : '') : null,
    el('span', { class: 'tx' }, foldedRowText(r, paint)),
    r.fold ? foldChip(r.fold) : null);
  if (r.id) followFoldedRow(row, r, ctx);
  else if (r.lines) row.addEventListener('click', () => ctx.toggleLines(r.lines));
  return row;
}
function foldedRowClass(r, selId) {
  return `ln ${r.banner ? 'banner' : ''} ${r.id || r.lines ? 'clickable' : ''} ${r.dim ? 'dimrow' : ''} ${r.id && r.id === selId ? 'hl' : ''} ${r.diff ? `diff-${r.diff}` : ''}`;
}
function foldedRowNumber(r, effective) {
  if (r.banner) return effective.has(r.id) ? '▾' : '▸';
  return r.no || '';
}
function foldedRowText(r, paint) {
  if (r.banner || r.dim || r.diff === 'removed' || !r.text) return r.text || ' ';
  return paint(r.text, r.no, r.path);
}
function foldChip(fold) {
  const body = fold === 'body';
  if (fold === 'unfolded') return el('span', { class: 'fold-chip open', title: 'Fold it again' }, '▴');
  return el('span', { class: 'fold-chip', title: body ? 'Folded' : fold }, body ? '⋯' : fold);
}
function followFoldedRow(row, r, ctx) {
  row.addEventListener('click', () => {
    const node = net().nodes.get(r.id);
    if (r.def && node && node.sym) ctx.go(refOf(node.sym));
    else { ctx.select(r.id); if (node && node.children.length) ctx.toggle(r.id); }
  });
  row.addEventListener('mouseenter', () => { const b = document.querySelector(`.viewport .nb[data-id="${CSS.escape(r.id)}"]`); if (b) b.classList.add('code-hover'); });
  row.addEventListener('mouseleave', () => document.querySelectorAll('.viewport .code-hover').forEach((b) => b.classList.remove('code-hover')));
}
