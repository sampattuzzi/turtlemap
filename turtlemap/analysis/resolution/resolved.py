from collections.abc import Mapping
from dataclasses import dataclass, replace

from turtlemap.analysis import model as m
from turtlemap.analysis.kinds import Kinds, main_type
from turtlemap.analysis.resolution.facts import Facts
from turtlemap.analysis.resolution.names import GlobalName, starts_at_variable
from turtlemap.analysis.resolution.shapes import CallShape, shape_of
from turtlemap.analysis.resolution.targets import target_id
from turtlemap.analysis.pin_type import PinType
from turtlemap.analysis.workspace.parsed import ParsedModule, Resolved, SymbolRef


@dataclass(frozen=True)
class ResolvedCall:
    target: Resolved
    shape: CallShape


@dataclass(frozen=True)
class ResolvedFunction:
    module: ParsedModule
    _names: Mapping[str, GlobalName]
    _kinds: Mapping[m.Node, Kinds]
    _calls: Mapping[m.Call, ResolvedCall]
    _getters: Mapping[m.Member, SymbolRef]
    _links: Mapping[m.Node, tuple[str, ...]]

    def name(self, dotted: str) -> GlobalName:
        return self._names.get(dotted) or GlobalName(dotted, None, ())

    def starts_at_variable(self, dotted: str) -> bool:
        return starts_at_variable(self.module, dotted)

    def type_of(self, node: m.Node) -> PinType:
        kinds = self._kinds.get(node, ())
        main = main_type(kinds)
        others = [kind.type.owner for kind in kinds if kind.type.owner != main.owner]
        refs = tuple(dict.fromkeys(ref for ref in others if ref is not None))
        return replace(main, also=refs) if refs else main

    def call(self, call: m.Call) -> ResolvedCall | None:
        return self._calls.get(call)

    def getter(self, member: m.Member) -> SymbolRef | None:
        return self._getters.get(member)

    def links(self, node: m.Node) -> tuple[str, ...]:
        return self._links.get(node, ())


def resolved(facts: Facts) -> ResolvedFunction:
    declarations = facts.names.declarations
    workspace = declarations.workspace
    links: dict[m.Node, dict[str, None]] = {}
    for reference in facts.references:
        link = target_id(workspace, reference.target)
        if link is not None:
            links.setdefault(reference.node, {})[link] = None
    return ResolvedFunction(
        module=facts.names.module,
        _names={
            name.dotted: replace(
                name, link=target_id(workspace, name.constant or name.resolved)
            )
            for name in facts.names.found()
        },
        _kinds=facts.kinds,
        _calls={
            call: ResolvedCall(
                callee.target,
                (
                    shape_of(declarations, callee.target, bound=callee.bound)
                    if isinstance(callee.target, SymbolRef)
                    else CallShape()
                ),
            )
            for call, callee in facts.callees.items()
        },
        _getters=facts.getters,
        _links={node: tuple(found) for node, found in links.items()},
    )
