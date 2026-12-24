from turtlemap.analysis import model as m
from turtlemap.analysis.kinds import Kind
from turtlemap.analysis.types import (
    UNKNOWN,
    Field,
    PinType,
    TypeResolver,
    TypeSystem,
    literal_type,
    native,
)
from turtlemap.analysis.unpacking import UnpackedField, receiver_fields
from turtlemap.analysis.workspace.parsed import ParsedClass, ParsedModule, SymbolRef

_MAX_VALUE = 48


def class_fields(types: TypeSystem, ref: SymbolRef) -> list[Field]:
    return types.workspace.reads.remembered(
        types.field_cache, ref, lambda: _class_fields(types, ref)
    )


def module_constants(module: ParsedModule) -> list[tuple[str, m.Assign]]:
    found: list[tuple[str, m.Assign]] = []
    for statement in module.body:
        if isinstance(statement, m.Assign) and module.language.is_constant(statement):
            target = statement.targets[0]
            assert isinstance(target, m.Name)
            found.append((target.id, statement))
    return found


def value_type(resolver: TypeResolver, value: m.Expr | None) -> PinType:
    profile = resolver.module.language.profile
    if value is None:
        return UNKNOWN
    if isinstance(value, m.Literal):
        return native(literal_type(value.value), profile.literal_labels)
    if isinstance(value, m.Unary) and isinstance(value.operand, m.Literal):
        return value_type(resolver, value.operand)
    if isinstance(value, m.Sequence) and value.kind in profile.sequence_kinds:
        label, cat = profile.sequence_kinds[value.kind]
        return PinType(label, cat)
    if isinstance(value, m.Comprehension):
        if value.kind == "dict":
            return PinType(*profile.mapping_kind)
        return PinType(value.kind, "list")
    if isinstance(value, m.Mapping):
        return PinType(*profile.mapping_kind)
    if isinstance(value, m.Template):
        return PinType("str", "str")
    if isinstance(value, m.Call):
        name = m.dotted_name(value.func)
        if name:
            resolved = resolver.named(name)
            if resolved.ref is not None or resolved.cat != "object":
                return resolved
    return UNKNOWN


def value_text(module: ParsedModule, value: m.Expr | None) -> str | None:
    if value is None:
        return None
    text = module.language.text(value).replace("\n", " ")
    return text if len(text) <= _MAX_VALUE else text[: _MAX_VALUE - 1] + "…"


def _class_fields(types: TypeSystem, ref: SymbolRef) -> list[Field]:
    module = types.workspace.module(ref.path)
    parsed = types.workspace.parsed_class(ref)
    if module is None or parsed is None:
        return []
    return _fields(
        types,
        types.resolver(module),
        module,
        parsed,
        types.class_category(ref) == "enum",
    )


def _fields(
    types: TypeSystem,
    resolver: TypeResolver,
    module: ParsedModule,
    parsed: ParsedClass,
    is_enum: bool,
) -> list[Field]:
    own_type = types.class_type(SymbolRef(module.path, parsed.qualname))
    collector = _FieldCollector(resolver, module, own_type if is_enum else None)
    for statement in parsed.node.body:
        collector.class_statement(statement)
    if not is_enum:
        receiver = module.language.profile.instance_receiver
        for method in _constructor_first(parsed):
            collector.method(method, method.implicit_receiver or receiver)
    return collector.fields()


class _FieldCollector:
    def __init__(
        self, resolver: TypeResolver, module: ParsedModule, enum_type: PinType | None
    ) -> None:
        self.resolver = resolver
        self.module = module
        self.enum_type = enum_type
        self.seen: dict[str, Field] = {}

    def fields(self) -> list[Field]:
        return list(self.seen.values())

    def class_statement(self, statement: m.Stmt) -> None:
        if isinstance(statement, m.Assign):
            self._class_assign(statement)

    def method(self, method: m.FunctionDecl, receiver: str) -> None:
        parameters = _parameter_kinds(self.resolver, method)
        for node in m.walk(method):
            if isinstance(node, m.Assign):
                self._method_assign(node, receiver, parameters)

    def _class_assign(self, statement: m.Assign) -> None:
        value = value_text(self.module, statement.value)
        if statement.annotation is not None:
            target = statement.targets[0]
            if isinstance(target, m.Name):
                self._add(target.id, self._annotated(statement.annotation), value)
            return
        for target in statement.targets:
            if isinstance(target, m.Name) and self._lists_class_name(target.id):
                self._add(target.id, Kind(self._class_value_type(statement)), value)

    def _lists_class_name(self, name: str) -> bool:
        if name.startswith("__"):
            return False
        return self.enum_type is not None or not name.startswith("_") or name.isupper()

    def _class_value_type(self, statement: m.Assign) -> PinType:
        if self.enum_type is not None:
            return self.enum_type
        return value_type(self.resolver, statement.value)

    def _method_assign(
        self, node: m.Assign, receiver: str, parameters: dict[str, Kind]
    ) -> None:
        if node.annotation is not None:
            member = _receiver_attribute(node.targets[0], receiver)
            if member is not None:
                self._add(member.attr, self._annotated(node.annotation))
            return
        for target in node.targets:
            member = _receiver_attribute(target, receiver)
            if member is not None:
                self._add(member.attr, self._assigned(node.value, parameters))
        for field in receiver_fields(
            node, receiver, self.module, self.resolver.system.workspace
        ):
            self._add(field.name, self._unpacked(field, parameters))

    def _add(self, name: str, kind: Kind, value: str | None = None) -> None:
        self.seen.setdefault(name, Field(name, kind.type, value, kind.annotation))

    def _annotated(self, annotation: m.TypeExpr) -> Kind:
        return Kind(self.resolver.annotation(annotation), (annotation, self.module))

    def _assigned(self, value: m.Expr | None, parameters: dict[str, Kind]) -> Kind:
        if isinstance(value, m.Name):
            return parameters.get(value.id, Kind(UNKNOWN))
        return Kind(value_type(self.resolver, value))

    def _unpacked(self, field: UnpackedField, parameters: dict[str, Kind]) -> Kind:
        if field.annotation is not None:
            part, owner = field.annotation
            return Kind(
                self.resolver.system.resolver(owner).annotation(part), (part, owner)
            )
        if field.value is not None:
            return self._assigned(field.value, parameters)
        return Kind(UNKNOWN)


def _constructor_first(parsed: ParsedClass) -> list[m.FunctionDecl]:
    methods = [s.function for s in parsed.node.body if isinstance(s, m.FunctionDef)]
    methods.sort(key=lambda method: 0 if method.is_constructor else 1)
    return methods


def _parameter_kinds(resolver: TypeResolver, method: m.FunctionDecl) -> dict[str, Kind]:
    return {
        parameter.name: Kind(
            resolver.annotation(parameter.annotation),
            (parameter.annotation, resolver.module),
        )
        for parameter in method.params
        if parameter.annotation is not None
        and parameter.kind in ("positional_only", "positional", "keyword_only")
    }


def _receiver_attribute(node: m.Expr, receiver: str) -> m.Member | None:
    if (
        isinstance(node, m.Member)
        and isinstance(node.value, m.Name)
        and node.value.id == receiver
    ):
        return node
    return None
