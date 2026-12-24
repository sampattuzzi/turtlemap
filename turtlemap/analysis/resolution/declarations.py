from collections.abc import Mapping
from dataclasses import dataclass, replace

from turtlemap.analysis import model as m
from turtlemap.analysis.fields import class_fields, value_type
from turtlemap.analysis.kinds import Kind, Kinds, known
from turtlemap.analysis.pin_type import PinType, substituted
from turtlemap.analysis.types import Field, TypeSystem
from turtlemap.analysis.workspace.parsed import ParsedModule, SymbolRef
from turtlemap.analysis.workspace.reads import Keys

METHOD = PinType("method", "callable")


@dataclass(frozen=True)
class OwnedField:
    owner: SymbolRef
    kinds: Kinds


class Declarations:
    def __init__(self, types: TypeSystem) -> None:
        self.types = types
        self.workspace = types.workspace
        self.type_parameters = types.type_parameters
        self._reads = types.workspace.reads
        self._fields: dict[SymbolRef, tuple[dict[str, OwnedField], Keys]] = {}
        self._returned: dict[SymbolRef, tuple[Kinds, Keys]] = {}
        self._methods: dict[tuple[SymbolRef, str], tuple[SymbolRef | None, Keys]] = {}
        self._properties: dict[SymbolRef, tuple[bool, Keys]] = {}

    def annotated(self, annotation: m.TypeExpr | None, module: ParsedModule) -> Kinds:
        if annotation is None:
            return ()
        return known(self.types.resolver(module).annotation(annotation))

    def own_fields(self, ref: SymbolRef) -> list[Field]:
        return class_fields(self.types, ref)

    def field(self, holder: SymbolRef, name: str) -> OwnedField | None:
        return self._fields_of(holder).get(name)

    def method(self, holder: SymbolRef, name: str) -> SymbolRef | None:
        return self._reads.remembered(
            self._methods,
            (holder, name),
            lambda: self.workspace.find_method(holder, name),
        )

    def getter(self, holder: SymbolRef, name: str) -> SymbolRef | None:
        found = self.method(holder, name)
        return found if found is not None and self.is_property(found) else None

    def is_property(self, method: SymbolRef) -> bool:
        return self._reads.remembered(
            self._properties,
            method,
            lambda: self.workspace.reads_as_property(method),
        )

    def member(self, owner: PinType, name: str) -> Kinds:
        holder = owner.owner
        if holder is None:
            return ()
        getter = self.getter(holder, name)
        if getter is not None:
            return self.returned(getter, owner)
        field = self.field(holder, name)
        if field is not None:
            return _with_arguments(field.kinds, self.types.generics.given(owner))
        return (Kind(METHOD),) if self.method(holder, name) is not None else ()

    def returned(self, function: SymbolRef, receiver: PinType | None = None) -> Kinds:
        found = self._reads.remembered(
            self._returned, function, lambda: self._declared_result(function)
        )
        if receiver is None or receiver.owner is None:
            return found
        generics = self.types.generics
        holder = receiver.args[0] if receiver.ref is None else receiver
        declaring = SymbolRef(function.path, function.sym.rpartition(".")[0])
        inherited = _with_arguments(
            found, generics.inherited(receiver.owner, declaring)
        )
        return _with_arguments(inherited, generics.given(holder))

    def bases(self, ref: SymbolRef) -> list[SymbolRef]:
        return [
            base
            for _, base in self.workspace.base_classes(ref)
            if isinstance(base, SymbolRef)
            and self.workspace.parsed_class(base) is not None
        ]

    def variable(self, module: ParsedModule, name: str) -> Kinds:
        annotation, value = module.variables[name]
        if annotation is not None:
            return self.annotated(annotation, module)
        return known(value_type(self.types.resolver(module), value))

    def _fields_of(self, ref: SymbolRef) -> dict[str, OwnedField]:
        return self._reads.remembered(
            self._fields, ref, lambda: self._merged_fields(ref)
        )

    def _merged_fields(self, ref: SymbolRef) -> dict[str, OwnedField]:
        merged: dict[str, OwnedField] = {}
        for ancestor in self.workspace.class_ancestry(ref):
            given = self.types.generics.inherited(ref, ancestor)
            for field in self.own_fields(ancestor):
                kinds = _with_arguments(known(field.type), given)
                nearer = merged.get(field.name)
                if nearer is None:
                    merged[field.name] = OwnedField(ancestor, kinds)
                elif not nearer.kinds:
                    merged[field.name] = OwnedField(nearer.owner, kinds)
        return merged

    def _declared_result(self, ref: SymbolRef) -> Kinds:
        function = self.workspace.parsed_function(ref)
        module = self.workspace.module(ref.path)
        if function is None or module is None:
            return ()
        return self.annotated(function.node.returns, module)


def _with_arguments(kinds: Kinds, given: Mapping[str, PinType]) -> Kinds:
    if not given:
        return kinds
    return tuple(replace(kind, type=substituted(kind.type, given)) for kind in kinds)
