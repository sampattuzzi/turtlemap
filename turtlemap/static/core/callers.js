import { FUNCTIONS, fnKey, isTestPath, linksInto, lookup, symbolId } from './data.js';
import { ensureFunction } from './project.js';
const CALL_KINDS = ['calls', 'creates'];
export const calledRef = (n) => n.runs || n.target;
export function callersOf(ref) {
  const found = linksInto(symbolId(ref)).filter((e) => CALL_KINDS.some((kind) => e.kinds.has(kind))).map((e) => callerFrom(e.from));
  const itself = FUNCTIONS.get(fnKey(ref));
  if (itself && sitesIn(itself, ref).length) found.push({ id: symbolId(ref), ref, sym: lookup(ref) });
  return found.sort(byReadingOrder);
}
export async function callSites(caller, ref) {
  return caller.sym ? sitesIn(await ensureFunction(caller.ref), ref) : [];
}
function sitesIn(body, ref) {
  return body.graph.nodes.filter((n) => n.kind !== 'entry' && n.diff !== 'removed' && sameRef(calledRef(n), ref));
}
function sameRef(a, b) { return Boolean(a && b) && a.path === b.path && a.sym === b.sym; }
function callerFrom(id) {
  const [kind, path, ...name] = id.split(':');
  const ref = { path, sym: name.join(':') };
  const sym = kind === 'c' ? null : lookup(ref);
  return { id, ref, sym: sym && sym.kind === 'function' ? sym : null };
}
function byReadingOrder(a, b) {
  return Number(isTestPath(a.ref.path)) - Number(isTestPath(b.ref.path)) || a.ref.path.localeCompare(b.ref.path) || lineOf(a) - lineOf(b);
}
function lineOf(caller) { return caller.sym ? caller.sym.line : 0; }
