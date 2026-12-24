from dataclasses import dataclass, field, replace

from turtlemap.analysis import model as m
from turtlemap.analysis.kinds import Kinds, joined, main_type
from turtlemap.analysis.resolution.names import GlobalNames
from turtlemap.analysis.resolution.shapes import CallShape, shape_of
from turtlemap.analysis.resolution.targets import Target, target_id
from turtlemap.analysis.type_parameters import FoundParameter
from turtlemap.analysis.types import PinType
from turtlemap.analysis.workspace.parsed import Resolved, SymbolRef


@dataclass(frozen=True)
class Reference:
    kind: str
    target: Target
    node: m.Node


@dataclass
class Facts:
    names: GlobalNames
    references: list[Reference] = field(default_factory=list)
    skipped: list[tuple[m.Stmt, Exception]] = field(default_factory=list)
    _kinds: dict[m.Node, Kinds] = field(default_factory=dict)
    _callees: dict[m.Call, Resolved] = field(default_factory=dict)
    _getters: dict[m.Member, SymbolRef] = field(default_factory=dict)
    _referred_by: dict[m.Node, list[Reference]] = field(default_factory=dict)
    _referred: set[tuple[m.Node, str, object]] = field(default_factory=set)

    def kinds_of(self, node: m.Node) -> Kinds:
        return self._kinds.get(node, ())

    def type_of(self, node: m.Node) -> PinType:
        kinds = self.kinds_of(node)
        main = main_type(kinds)
        also = [
            kind.type.ref for kind in kinds if kind.type.ref not in (None, main.ref)
        ]
        refs = tuple(dict.fromkeys(ref for ref in also if ref is not None))
        return replace(main, also=refs) if refs else main

    def links(self, node: m.Node) -> tuple[str, ...]:
        workspace = self.names.declarations.workspace
        ids = [
            target_id(workspace, reference.target)
            for reference in self._referred_by.get(node, ())
        ]
        return tuple(dict.fromkeys(link for link in ids if link is not None))

    def shape_of(self, ref: SymbolRef, *, bound: bool = False) -> CallShape:
        return shape_of(self.names.declarations, ref, bound=bound)

    def callee(self, call: m.Call) -> Resolved | None:
        return self._callees.get(call)

    def getter(self, member: m.Member) -> SymbolRef | None:
        return self._getters.get(member)

    def record(self, node: m.Node, kinds: Kinds) -> None:
        earlier = self._kinds.get(node)
        self._kinds[node] = joined((earlier, kinds)) if earlier else kinds

    def record_callee(self, call: m.Call, target: Resolved) -> None:
        self._callees.setdefault(call, target)

    def record_getter(self, member: m.Member, getter: SymbolRef) -> None:
        self._getters.setdefault(member, getter)

    def refer(self, node: m.Node, kind: str, target: Target | None) -> None:
        if target is None:
            return
        key = target.id if isinstance(target, FoundParameter) else target
        if (node, kind, key) not in self._referred:
            self._referred.add((node, kind, key))
            reference = Reference(kind, target, node)
            self.references.append(reference)
            self._referred_by.setdefault(node, []).append(reference)
