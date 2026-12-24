import { FUNCTIONS, fnKey, isTestPath, linksFrom, linksInto, lookup, symbolId } from './data.js';
import { ensureFunction } from './project.js';
const CALL_KINDS = ['calls', 'creates'];
const BASE_KINDS = ['inherits', 'realizes'];
const CONSTRUCTORS = ['__init__', '__new__', 'constructor'];
const THROUGH_SUPER = /^super(\(\))?\./;
export const calledRef = (n) => n.runs || n.target;
export function callersOf(ref) {
  const found = directCallers(ref);
  const itself = FUNCTIONS.get(fnKey(ref));
  if (itself && sitesIn(itself, ref).length) found.push({ id: symbolId(ref), ref, sym: lookup(ref), called: ref, through: null });
  for (const base of overriddenBy(ref)) found.push(...directCallers(base, base));
  return found.sort(byReadingOrder);
}
export async function callSites(caller) {
  if (!caller.sym) return { sites: [], onlyBase: false };
  const found = sitesIn(await ensureFunction(caller.ref), caller.called);
  const sites = caller.through ? found.filter((n) => !THROUGH_SUPER.test(n.title)) : found;
  return { sites, onlyBase: found.length > 0 && !sites.length };
}
function directCallers(ref, through = null) {
  return linksInto(symbolId(ref)).filter((e) => hasKind(e, CALL_KINDS)).map((e) => ({ ...callerFrom(e.from), called: ref, through }));
}
function overriddenBy(ref) {
  const method = lookup(ref);
  if (!method || !method.owner || CONSTRUCTORS.includes(method.name)) return [];
  const seen = new Set(), found = [];
  const waiting = [`cls:${ref.path}:${method.owner}`];
  while (waiting.length) {
    for (const { to } of linksFrom(waiting.shift()).filter((e) => hasKind(e, BASE_KINDS))) {
      if (seen.has(to)) continue;
      seen.add(to);
      waiting.push(to);
      const { path, sym } = refFrom(to);
      const base = { path, sym: `${sym}.${method.name}` };
      if (lookup(base)) found.push(base);
    }
  }
  return found;
}
function hasKind(edge, kinds) { return kinds.some((kind) => edge.kinds.has(kind)); }
function sitesIn(body, ref) {
  return body.graph.nodes.filter((n) => n.kind !== 'entry' && n.diff !== 'removed' && sameRef(calledRef(n), ref));
}
function sameRef(a, b) { return Boolean(a && b) && a.path === b.path && a.sym === b.sym; }
function callerFrom(id) {
  const ref = refFrom(id);
  const sym = id.startsWith('c:') ? null : lookup(ref);
  return { id, ref, sym: sym && sym.kind === 'function' ? sym : null };
}
function refFrom(id) {
  const [, path, ...name] = id.split(':');
  return { path, sym: name.join(':') };
}
function byReadingOrder(a, b) {
  return Number(isTestPath(a.ref.path)) - Number(isTestPath(b.ref.path)) || a.ref.path.localeCompare(b.ref.path) || lineOf(a) - lineOf(b);
}
function lineOf(caller) { return caller.sym ? caller.sym.line : 0; }
