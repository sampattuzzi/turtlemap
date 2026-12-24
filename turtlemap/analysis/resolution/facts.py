from dataclasses import dataclass, field

from turtlemap.analysis import model as m
from turtlemap.analysis.kinds import Kinds, joined
from turtlemap.analysis.resolution.names import GlobalNames
from turtlemap.analysis.resolution.targets import Target
from turtlemap.analysis.type_parameters import FoundParameter
from turtlemap.analysis.workspace.parsed import Resolved, SymbolRef


@dataclass(frozen=True)
class Reference:
    kind: str
    target: Target
    node: m.Node


@dataclass(frozen=True)
class FoundCallee:
    target: Resolved
    bound: bool


@dataclass
class Facts:
    names: GlobalNames
    references: list[Reference] = field(default_factory=list)
    skipped: list[tuple[m.Stmt, Exception]] = field(default_factory=list)
    kinds: dict[m.Node, Kinds] = field(default_factory=dict)
    callees: dict[m.Call, FoundCallee] = field(default_factory=dict)
    getters: dict[m.Member, SymbolRef] = field(default_factory=dict)
    _referred: set[tuple[m.Node, str, object]] = field(default_factory=set)

    def kinds_of(self, node: m.Node) -> Kinds:
        return self.kinds.get(node, ())

    def record(self, node: m.Node, kinds: Kinds) -> None:
        earlier = self.kinds.get(node)
        self.kinds[node] = joined((earlier, kinds)) if earlier else kinds

    def record_callee(self, call: m.Call, target: Resolved, *, bound: bool) -> None:
        if call not in self.callees:
            self.callees[call] = FoundCallee(target, bound)

    def record_getter(self, member: m.Member, getter: SymbolRef) -> None:
        self.getters.setdefault(member, getter)

    def refer(self, node: m.Node, kind: str, target: Target | None) -> None:
        if target is None:
            return
        key = target.id if isinstance(target, FoundParameter) else target
        if (node, kind, key) not in self._referred:
            self._referred.add((node, kind, key))
            self.references.append(Reference(kind, target, node))
