import { KIND } from './nodes.js';
import { plain } from '../canvas/scene.js';
import { DIFF, FUNCTIONS, fnKey, lookup, net, symbolId } from '../core/data.js';
import { shortFile } from '../core/project.js';
import { baseName, el, speak } from '../core/dom.js';
import { codePainter } from '../core/highlight.js';
import { DIFF_SIGN, DIFF_WORD, netLabel, refOf } from '../map/boxes.js';
import { linkSections } from '../map/links.js';
const DESCRIPTIONS = new Map([
  ['entry', (n, ins, outs) => `The function starts here. It takes ${outs.join(', ') || 'nothing'}.`],
  ['break', (n, ins, outs) => `Reads ${outs.join(', ')} out of ${ins[0]}.`],
  ['make', (n, ins) => `Builds a new ${n.title.slice(5)} from ${ins.join(', ')}.`],
  ['select', (n, ins) => (n.ins.length > 3 ? `Picks one value depending on ${ins[0]}: ${ins.slice(1).join(', ')}. ${n.note || ''}` : 'Gives back "if true" when the condition holds, otherwise "if false". This is how an if-and-return shows up as dataflow.')],
  ['branch', () => 'Decides which way the white execution line goes next: True or False.'],
  ['return', (n, ins) => `Gives back ${ins.length ? n.ins[0].type.label : 'nothing'} to whoever called this function.`],
  ['op', (n) => `${n.title}: works out a ${n.outs[0] ? n.outs[0].type.label : 'value'} from its inputs.`],
  ['lit', (n) => `The fixed value ${n.title}.`],
  ['var', (n) => `Reads ${n.title}, which is defined at module level.`],
  ['set', (n) => `Stores a value as ${n.title.slice(4)}, so other methods can use it later.`],
  ['raise', (n) => `Stops with an error. ${n.note || ''}`],
]);
function describe(n) {
  const ins = n.ins.map((p) => p.name).filter(Boolean);
  const outs = n.outs.map((o) => o.name).filter(Boolean);
  return (DESCRIPTIONS.get(n.kind) || describeCall)(n, ins, outs);
}
function describeCall(n, ins, outs) {
  return `Calls ${n.title}${ins.length ? ` with ${ins.join(', ')}` : ''}${outs.length ? `, giving ${outs.join(', ')}` : ''}.${n.note ? ' ' + n.note + '.' : ''}`;
}
export function codePanel(container, sym, node, ctx) {
  const before = container.querySelector(':scope > .code-panel > .code-view');
  container.querySelectorAll(':scope > :not(.resize-bar)').forEach((c) => c.remove());
  const panel = el('div', { class: 'code-panel' });
  container.append(panel);
  const ex = el('div', { class: 'explain' });
  panel.append(ex);
  if (!sym) { ex.append(el('div', { class: 'kind' }, 'Code'), el('p', {}, 'Click a node to see its line of code, or click a line of code to find its node. Press ⧉ on a call (or double-click it) to unfold its code right there. Press Go into on an unfolded frame to make it the whole view; ← takes you back with everything still unfolded.')); return; }
  if (node) explainNode(ex, sym, node, ctx); else explainSymbol(ex, sym, ctx);
  const codeRows = sym.codeLines || (sym.code ? sym.code.split('\n').map((t, i) => [sym.line + i, t]) : null);
  if (!codeRows) return;
  const view = codeView(sym, node, codeRows);
  panel.append(view);
  if (before && before.dataset.qual === sym.qual && before.dataset.path === sym.file) view.scrollTop = before.scrollTop;
  if (ctx.reveal) view.addEventListener('click', (e) => revealClickedLine(e, sym, ctx.reveal));
}
function revealClickedLine(e, sym, reveal) {
  const row = e.target.closest('.ln[data-line]');
  if (!row || e.target.closest('.no') || String(window.getSelection())) return;
  reveal(sym, Number(row.dataset.line));
}
function explainNode(ex, sym, node, ctx) {
  ex.append(el('div', { class: 'kind' }, KIND[node.kind] ? KIND[node.kind][1] : 'Node'), el('h2', {}, node.kind === 'entry' ? sym.name : node.title));
  const text = describe(node);
  ex.append(el('p', {}, text));
  const acts = el('div', { class: 'actions' }, el('button', { class: 'btn small', onclick: () => speak(text) }, '🔊 Read aloud'));
  if (node.target && lookup(node.target) && node.kind !== 'entry') acts.append(el('button', { class: 'btn small', onclick: () => ctx.activate(node.target, null, null) }, node.target.path === sym.file ? 'Go into it' : `Go into it (${baseName(node.target.path)})`));
  ex.append(acts);
  if (node.kind === 'entry') callerSection(ex, sym, ctx);
  else nodeLinks(ex, node, ctx);
  if (ctx.focus) pinSections(ex, sym, node, ctx);
}
const LINK_TITLES = new Map([['make', 'Builds'], ['set', 'Sets'], ['var', 'Reads'], ['break', 'Reads from']]);
function nodeLinks(ex, node, ctx) {
  const ids = node.links || (node.target ? [symbolId(node.target)] : []);
  const links = ids.map((id) => mapLink(id, ctx)).filter(Boolean);
  if (!links.length) return;
  ex.append(el('div', { class: 'kind' }, LINK_TITLES.get(node.kind) || 'Runs'), el('div', { class: 'node-links' }, links));
}
function mapLink(id, ctx, label = null) {
  const found = id && net().nodes.get(id);
  if (!found || !ctx.show) return null;
  const home = found.path ? shortFile(found.path) : null;
  return el('button', { class: 'link-end', 'data-map-link': id, title: `Show ${netLabel(id)} on the map`, onclick: () => ctx.show(id) }, label || netLabel(id), home && !label ? el('span', { class: 'link-home' }, ` ${home}`) : null);
}
function callerSection(ex, sym, ctx) {
  if (!ctx.callers) return;
  ex.append(el('div', { class: 'kind' }, 'Called from'), ctx.callers(refOf(sym)));
}
function typeLinks(type, ctx) {
  const main = [type.ref, type.items].filter(Boolean);
  const ids = new Map([...main.map((ref) => [baseSymbol(ref), ref]), ...Object.entries(type.names || {})].map(([name, ref]) => [name, namedId(ref)]));
  const linked = new Set();
  const words = type.label.split(/([A-Za-z_$][\w$]*)/).flatMap((word, i) => {
    if (i % 2 === 0) return word.split(/(?<=[[(,|])/).flatMap((mark) => [mark, el('wbr')]);
    const link = ids.has(word) && mapLink(ids.get(word), ctx, word);
    if (link) linked.add(ids.get(word));
    return [link || word];
  });
  const whole = !linked.size && main.length ? mapLink(namedId(main[0]), ctx, type.label) : null;
  const others = [...new Set((type.also || []).map(namedId))].filter((id) => !linked.has(id)).map((id) => mapLink(id, ctx, netLabel(id))).filter(Boolean);
  return [el('span', { class: 'pin-type', style: `color:var(--t-${type.cat})` }, whole || words), ...others.flatMap((link) => [el('span', { class: 'udim' }, ' or '), link])];
}
function baseSymbol(ref) { return ref.sym.split('.').pop(); }
function namedId(ref) { return symbolId(ref) || `c:${ref.path}:${ref.sym}`; }
function pinSections(ex, sym, node, ctx) {
  const data = FUNCTIONS.get(fnKey(refOf(sym)));
  if (!data) return;
  const graph = data.graph, byId = new Map(graph.nodes.map((n) => [n.id, n]));
  const name = (id) => nodeName(byId.get(id), sym);
  const jump = (e, id, text) => el('button', { class: 'link-end', 'data-node-link': id, title: `Show the wire to ${name(id)}`, onclick: () => ctx.pickWire(sym, e) }, text);
  const edges = graph.edges || [], exec = graph.exec || [];
  const inputs = [
    ...exec.filter((e) => e.to === node.id).map((e) => pinRow('runs after', null, [jump(e, e.from, name(e.from))])),
    ...(node.ins || []).map((p) => {
      const from = edges.filter((e) => e.to === node.id && e.tp === p.name);
      const sources = from.length ? from.map((e) => jump(e, e.from, e.fp ? `${name(e.from)} › ${plain(e.fp)}` : name(e.from))) : [el('span', { class: 'udim' }, p.lit != null ? p.lit : 'not connected')];
      return pinRow(plain(p.name) || 'value', p.type, sources, ctx);
    }),
  ];
  const outputs = [
    ...(node.outs || []).map((o) => {
      const to = edges.filter((e) => e.from === node.id && e.fp === o.name);
      return pinRow(plain(o.name) || 'value', o.type, to.length ? to.map((e) => jump(e, e.to, e.tp ? `${name(e.to)} › ${plain(e.tp)}` : name(e.to))) : [el('span', { class: 'udim' }, 'not used')], ctx, o.links);
    }),
    ...exec.filter((e) => e.from === node.id).map((e) => pinRow(e.fp && e.fp !== 'then' ? `then (${e.fp})` : 'then', null, [jump(e, e.to, name(e.to))])),
  ];
  ex.append(el('div', { class: 'kind' }, 'Inputs', el('span', { class: 'link-count' }, ` ${inputs.length}`)), inputs.length ? el('div', { class: 'pin-list' }, inputs) : el('p', { class: 'udim' }, 'None.'));
  ex.append(el('div', { class: 'kind' }, 'Outputs', el('span', { class: 'link-count' }, ` ${outputs.length}`)), outputs.length ? el('div', { class: 'pin-list' }, outputs) : el('p', { class: 'udim' }, 'None.'));
}
function pinRow(label, type, ends, ctx, links = []) {
  const property = links.map((id) => mapLink(id, ctx, label)).find(Boolean);
  return el('div', { class: 'pin-row' },
    el('span', { class: 'pin-name', style: type ? `color:var(--t-${type.cat})` : null, title: type ? type.label : 'execution order' }, property || label),
    el('span', { class: 'pin-ends' }, ends),
    type ? el('span', { class: 'pin-kind' }, typeLinks(type, ctx)) : null);
}
function nodeName(n, sym) {
  if (!n) return '?';
  return plain(n.kind === 'entry' ? sym.name : n.title || n.kind);
}
export function wireDetails(ex, wires, ctx) {
  ex.append(el('div', { class: 'kind' }, wires.length > 1 ? `${wires.length} wires` : 'Wire'));
  const end = (v, key) => el('button', { class: 'link-end', 'data-node-link': v.data.id, title: 'Show this node', onclick: () => ctx.focus(v.data.id) }, `${plain(v.data.kind === 'entry' ? 'start' : v.data.title || v.data.kind)}${key.replace(/^(out|in):/, '') && !['then', 'exec-in', 'start'].includes(key) ? ` › ${plain(key.replace(/^(out|in):/, ''))}` : ''}`);
  for (const w of wires) {
    ex.append(el('div', { class: 'wire-ends' }, end(w.a, w.ak), el('span', { class: 'udim' }, ' → '), end(w.b, w.bk)));
    ex.append(w.cls === 'exec' ? el('p', { class: 'udim' }, 'Runs next, in this order') : el('p', { class: 'wire-kind' }, w.cls === 'cell' ? 'the variable itself · ' : null, carriedType(w) ? typeLinks(carriedType(w), ctx) : 'Any'));
  }
}
function carriedType(w) {
  const used = w.cls === 'cell' && (w.b.data.ins || []).find((p) => `in:${p.name}` === w.bk);
  return used ? used.type : w.type;
}
function explainSymbol(ex, sym, ctx) {
  ex.append(el('div', { class: 'kind' }, symbolKindLabel(sym)), el('h2', {}, sym.qual));
  const node = net().nodes.get(symbolId(refOf(sym)));
  if (node) linkSections(ex, node, { go: (ref) => ctx.activate(ref, null, null), show: ctx.show });
}
function symbolKindLabel(sym) {
  if (sym.kind === 'function') return sym.owner ? `method of ${sym.owner}` : 'function';
  return sym.kind === 'enum' ? 'enum' : 'class';
}
function codeView(sym, node, codeRows) {
  const cv = el('div', { class: 'code-view', 'data-path': sym.file, 'data-qual': sym.qual });
  const removed = Boolean(node && node.diff === 'removed');
  const target = removed ? node.baseLine : node ? node.line : null;
  const paint = codePainter(null, sym.file);
  codeRows.forEach(([no, ln, change]) => {
    const hit = target && no === target && node.kind !== 'entry' && (change === 'removed') === removed;
    cv.append(codeLineEl(sym, no, ln, change, hit, paint));
  });
  const hl = cv.querySelector('.hl'); if (hl) requestAnimationFrame(() => hl.scrollIntoView({ block: 'nearest' }));
  return cv;
}
function codeLineEl(sym, no, ln, change, hit, paint) {
  return el('div', { class: `ln ${hit ? 'hl' : ''} ${change ? `diff-${change}` : ''}`, title: change ? DIFF_WORD[change] : null, 'data-path': change === 'removed' ? null : sym.file, 'data-line': change === 'removed' ? null : no, 'data-qual': sym.kind === 'function' ? sym.qual : null }, el('span', { class: 'no' }, no), DIFF ? el('span', { class: 'sign' }, change ? DIFF_SIGN[change] : '') : null, el('span', { class: 'tx' }, change === 'removed' || !ln ? ln || ' ' : paint(ln, no)));
}
