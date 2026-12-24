from dataclasses import dataclass

from turtlemap.analysis import model as m
from turtlemap.analysis.fields import class_fields, module_constants, value_type
from turtlemap.analysis.kinds import Kind, Kinds, joined, known
from turtlemap.analysis.type_parameters import TypeParameters
from turtlemap.analysis.types import UNKNOWN, Field, PinType, TypeSystem
from turtlemap.analysis.workspace.parsed import ParsedModule, SymbolRef
from turtlemap.analysis.workspace.reads import Keys

METHOD = PinType("method", "callable")


@dataclass(frozen=True)
class OwnedField:
    owner: SymbolRef
    kinds: Kinds


@dataclass(frozen=True)
class ConstantRef:
    path: str
    name: str


class Declarations:
    def __init__(self, types: TypeSystem) -> None:
        self.types = types
        self.workspace = types.workspace
        self.type_parameters = TypeParameters(types.workspace)
        self._reads = types.workspace.reads
        self._fields: dict[SymbolRef, tuple[dict[str, OwnedField], Keys]] = {}
        self._returned: dict[SymbolRef, tuple[Kinds, Keys]] = {}
        self._methods: dict[tuple[SymbolRef, str], tuple[SymbolRef | None, Keys]] = {}
        self._properties: dict[SymbolRef, tuple[bool, Keys]] = {}
        self._constant_names: dict[str, frozenset[str]] = {}
        self._constants: dict[tuple[str, str], tuple[ConstantRef | None, Keys]] = {}

    def annotated(self, annotation: m.TypeExpr | None, module: ParsedModule) -> Kinds:
        if annotation is None:
            return ()
        pin = self.types.resolver(module).annotation(annotation)
        return known(pin, (annotation, module))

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
        if owner.ref is None:
            return ()
        getter = self.getter(owner.ref, name)
        if getter is not None:
            return self.returned(getter)
        field = self.field(owner.ref, name)
        if field is not None:
            return field.kinds
        return (Kind(METHOD),) if self.method(owner.ref, name) is not None else ()

    def returned(self, function: SymbolRef) -> Kinds:
        return self._reads.remembered(
            self._returned, function, lambda: self._declared_result(function)
        )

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

    def constant(self, module: ParsedModule, dotted: str) -> ConstantRef | None:
        return self._reads.remembered(
            self._constants,
            (module.path, dotted),
            lambda: self._find_constant(module, dotted),
        )

    def _fields_of(self, ref: SymbolRef) -> dict[str, OwnedField]:
        return self._reads.remembered(
            self._fields, ref, lambda: self._merged_fields(ref)
        )

    def _merged_fields(self, ref: SymbolRef) -> dict[str, OwnedField]:
        merged: dict[str, OwnedField] = {}
        for ancestor in self.workspace.class_ancestry(ref):
            for field in self.own_fields(ancestor):
                kinds = known(field.type, field.annotation)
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

    def _find_constant(self, module: ParsedModule, dotted: str) -> ConstantRef | None:
        head, _, rest = dotted.partition(".")
        if not rest and head in self._constants_in(module):
            return ConstantRef(module.path, head)
        binding = module.imports.get(head)
        if binding is None:
            if rest:
                return None
            for neighbour in self.workspace.script_neighbours(module):
                if head in self._constants_in(neighbour):
                    return ConstantRef(neighbour.path, head)
            return None
        module_name, _, name = (
            binding.absolute + ("." + rest if rest else "")
        ).rpartition(".")
        path = self.workspace.index.find_module(module_name, near=module.path)
        target = self.workspace.module(path) if path else None
        if target is None or name not in self._constants_in(target):
            return None
        return ConstantRef(target.path, name)

    def _constants_in(self, module: ParsedModule) -> frozenset[str]:
        if module.path not in self._constant_names:
            self._constant_names[module.path] = frozenset(
                name for name, _ in module_constants(module)
            )
        return self._constant_names[module.path]
