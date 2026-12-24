from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from turtlemap.analysis import model as m
from turtlemap.analysis.kinds import Kinds, main_type
from turtlemap.analysis.pin_type import PinType
from turtlemap.analysis.resolution.declarations import Declarations
from turtlemap.analysis.resolution.facts import Facts
from turtlemap.analysis.resolution.resolver import resolve_function, resolve_value
from turtlemap.analysis.resolution.targets import Target, target_id
from turtlemap.analysis.type_parameters import bound_names
from turtlemap.analysis.types import TypeSystem
from turtlemap.analysis.workspace.parsed import (
    ExternalRef,
    ParsedClass,
    ParsedFunction,
    ParsedModule,
    SymbolRef,
)

TYPED_PARAMETERS = frozenset({"positional_only", "positional", "keyword_only"})


@dataclass
class DependencyCollector:
    declarations: Declarations
    edges: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    external_names: set[tuple[str, str | None]] = field(default_factory=set)

    @property
    def types(self) -> TypeSystem:
        return self.declarations.types

    def collect(self, module: ParsedModule) -> None:
        for found in self.declarations.type_parameters.declared(module).values():
            for name in bound_names(found.parameter):
                self.link(
                    found.id,
                    self.target_id(self.types.workspace.resolve(module, name)),
                    "bound",
                )
        for parsed in module.classes.values():
            self._collect_class(module, parsed)
        for function in module.functions.values():
            source = _function_id(module, function)
            facts = resolve_function(self.declarations, module, function)
            self._collect_signature(module, function, facts, source)
            self._link_references(source, facts)
        for name, statement in module.constants.items():
            self._collect_constant(module, name, statement)

    def collect_alone(
        self, module: ParsedModule
    ) -> tuple[list[list[Any]], frozenset[tuple[str, str | None]]]:
        self.edges = {}
        self.external_names = set()
        self.collect(module)
        edges = [
            [
                entry["from"],
                entry["to"],
                sorted(entry["kinds"]),
                sorted(entry["labels"]),
            ]
            for entry in self.edges.values()
        ]
        return edges, frozenset(self.external_names)

    def link(
        self, source: str, target: str | None, kind: str, label: str | None = None
    ) -> None:
        if target is None or source == target:
            return
        entry = self.edges.setdefault(
            (source, target),
            {"from": source, "to": target, "kinds": set(), "labels": set()},
        )
        entry["kinds"].add(kind)
        if label:
            entry["labels"].add(label)

    def target_id(self, target: Target | None) -> str | None:
        if isinstance(target, ExternalRef):
            self.external_names.add((target.module, target.name))
        return target_id(self.types.workspace, target)

    def _collect_constant(
        self, module: ParsedModule, name: str, statement: m.Assign
    ) -> None:
        source = f"c:{module.path}:{name}"
        if statement.annotation is not None:
            self._link_type(
                source, self.declarations.annotated(statement.annotation, module)
            )
        if statement.value is not None:
            facts = resolve_value(self.declarations, module, statement.value)
            self._link_references(source, facts)

    def _collect_signature(
        self, module: ParsedModule, function: ParsedFunction, facts: Facts, source: str
    ) -> None:
        node = function.node
        for parameter in node.params:
            if parameter.annotation is not None and parameter.kind in TYPED_PARAMETERS:
                self._link_type(source, facts.kinds_of(parameter))
        if node.returns is not None:
            self._link_type(source, self.declarations.annotated(node.returns, module))
        signature = [
            *(p.annotation for p in node.params if p.annotation is not None),
            *([node.returns] if node.returns is not None else []),
        ]
        for found in self.declarations.type_parameters.mentioned(module, signature):
            self.link(source, found.id, "uses")

    def _link_type(self, source: str, kinds: Kinds) -> None:
        for ref in _classes_in(main_type(kinds)):
            self.link(source, self.target_id(ref), "uses")

    def _link_references(self, source: str, facts: Facts) -> None:
        for reference in facts.references:
            self.link(source, self.target_id(reference.target), reference.kind)

    def _collect_class(self, module: ParsedModule, parsed: ParsedClass) -> None:
        ref = SymbolRef(module.path, parsed.qualname)
        class_id = f"cls:{module.path}:{parsed.qualname}"
        for found in self.declarations.type_parameters.mentioned(
            module, parsed.node.bases
        ):
            self.link(class_id, found.id, "uses")
        for label, base in self.types.workspace.base_classes(ref):
            target = self.target_id(base)
            last = label.split("[")[0].rsplit(".", 1)[-1]
            is_protocol = last in module.language.profile.types.interface_bases or (
                isinstance(base, SymbolRef)
                and self.types.class_category(base) == "iface"
            )
            self.link(class_id, target, "realizes" if is_protocol else "inherits")
        if self.types.class_category(ref) == "enum":
            return
        for field in self.declarations.own_fields(ref):
            for held in _classes_in(field.type):
                self.link(
                    f"f:{module.path}:{parsed.qualname}.{field.name}",
                    self.target_id(held),
                    "has",
                    field.name,
                )


def _classes_in(pin: PinType) -> list[SymbolRef]:
    return [part.ref for part in pin.walk() if part.ref is not None]


def edge_table(edges: Iterable[list[Any]]) -> dict[str, Any]:
    ids: dict[str, int] = {}
    rows: list[list[Any]] = []
    for source, target, kinds, labels in edges:
        row: list[Any] = [
            ids.setdefault(source, len(ids)),
            ids.setdefault(target, len(ids)),
            ",".join(sorted(shown_kinds(kinds))),
        ]
        if labels:
            row.append(",".join(labels))
        rows.append(row)
    return {"ids": list(ids), "rows": rows}


def shown_kinds(kinds: Iterable[str]) -> frozenset[str]:
    shown = set(kinds)
    if shown & {"calls", "creates"}:
        shown.discard("uses")
    return frozenset(shown)


def _function_id(module: ParsedModule, function: ParsedFunction) -> str:
    kind = "m" if function.class_qualname else "fn"
    return f"{kind}:{module.path}:{function.qualname}"
