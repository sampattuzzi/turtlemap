import re
from dataclasses import dataclass, replace

from turtlemap.analysis import model as m
from turtlemap.analysis.generics import Generics
from turtlemap.analysis.pin_type import (
    REST,
    UNKNOWN,
    Holding,
    PinType,
    literal_type,
    union_of,
    unwrapped,
)
from turtlemap.analysis.type_parameters import TypeParameters
from turtlemap.analysis.workspace.parsed import (
    ExternalRef,
    ParsedModule,
    SymbolRef,
)
from turtlemap.analysis.workspace.reads import Keys
from turtlemap.analysis.workspace.workspace import Workspace
from turtlemap.languages.language import TypeNames

_MODULE_PREFIX = re.compile(r"\b(?:[A-Za-z_]\w*\.)+([A-Za-z_]\w*)")


@dataclass(frozen=True)
class Field:
    name: str
    type: PinType
    value: str | None


def clean_label(text: str) -> str:
    return _MODULE_PREFIX.sub(r"\1", text).replace("'", "").replace('"', "")


class TypeSystem:
    def __init__(self, workspace: Workspace) -> None:
        self.workspace = workspace
        self.type_parameters = TypeParameters(workspace)
        self.generics = Generics(self)
        self._categories: dict[SymbolRef, tuple[str, Keys]] = {}
        self.field_cache: dict[SymbolRef, tuple[list[Field], Keys]] = {}
        self._computing: set[SymbolRef] = set()

    def resolver(self, module: ParsedModule) -> "TypeResolver":
        return TypeResolver(self, module)

    def class_category(self, ref: SymbolRef) -> str:
        if ref in self._computing and ref not in self._categories:
            return "object"
        return self.workspace.reads.remembered(
            self._categories, ref, lambda: self._guarded_category(ref)
        )

    def _guarded_category(self, ref: SymbolRef) -> str:
        self._computing.add(ref)
        try:
            return self._compute_category(ref)
        finally:
            self._computing.discard(ref)

    def stereotype(self, ref: SymbolRef) -> str | None:
        parsed = self.workspace.parsed_class(ref)
        module = self.workspace.module(ref.path)
        if parsed is None or module is None:
            return None
        if parsed.node.kind != "class":
            return parsed.node.kind
        category = self.class_category(ref)
        if category == "enum":
            return "enum"
        if category == "iface":
            return "protocol"
        if category == "struct":
            return self._struct_stereotype(ref, module.language.profile.types)
        if self._is_exception(ref):
            return "exception"
        if ref.sym.endswith("Mixin"):
            return "mixin"
        return None

    def _struct_stereotype(self, ref: SymbolRef, names: TypeNames) -> str:
        labels = {_base_name(label) for label, _ in self.workspace.base_classes(ref)}
        if labels & names.model_bases:
            return "model"
        if "NamedTuple" in labels:
            return "namedtuple"
        if "TypedDict" in labels:
            return "typeddict"
        return "dataclass"

    def _is_exception(self, ref: SymbolRef) -> bool:
        return any(
            last in ("Exception", "BaseException", "Warning") or last.endswith("Error")
            for ancestor in self.workspace.class_ancestry(ref)
            for last in (
                _base_name(label) for label, _ in self.workspace.base_classes(ancestor)
            )
        )

    def class_type(self, ref: SymbolRef) -> PinType:
        category = self.class_category(ref)
        return PinType(
            ref.sym.rsplit(".", 1)[-1],
            "object" if category == "iface" else category,
            ref=ref,
        )

    def _compute_category(self, ref: SymbolRef) -> str:
        parsed = self.workspace.parsed_class(ref)
        module = self.workspace.module(ref.path)
        if parsed is None or module is None:
            return "object"
        if parsed.node.kind == "interface":
            return "iface"
        if parsed.node.kind == "enum":
            return "enum"
        names = module.language.profile.types
        if _has_struct_decorator(parsed.node, names):
            return "struct"
        return self._category_from_bases(ref, names)

    def _category_from_bases(self, ref: SymbolRef, names: TypeNames) -> str:
        for label, base in self.workspace.base_classes(ref):
            last = _base_name(label)
            if last in names.enum_bases:
                return "enum"
            if last in names.struct_bases:
                return "struct"
            if last in names.interface_bases:
                return "iface"
            if (
                isinstance(base, SymbolRef)
                and self.workspace.parsed_class(base) is not None
            ):
                inherited = self.class_category(base)
                if inherited in ("enum", "struct"):
                    return inherited
        return "object"


class TypeResolver:
    def __init__(self, system: TypeSystem, module: ParsedModule) -> None:
        self.system = system
        self.module = module
        self.names: TypeNames = module.language.profile.types

    def annotation(self, node: m.TypeExpr | None) -> PinType:
        try:
            return unwrapped(self._read(node))
        except RecursionError:
            return UNKNOWN

    def named(self, dotted: str) -> PinType:
        last = dotted.rsplit(".", 1)[-1]
        workspace = self.system.workspace
        resolved = workspace.resolve(self.module, dotted)
        if (
            isinstance(resolved, SymbolRef)
            and workspace.parsed_class(resolved) is not None
        ):
            return self.system.class_type(resolved)
        names = self.names
        for category, known in (
            ("list", names.lists),
            ("map", names.maps),
            ("callable", names.callables),
            ("class", names.class_types),
        ):
            if last in known:
                return PinType(last, category)
        if last in names.scalars:
            return PinType(last, names.scalars[last])
        if isinstance(resolved, ExternalRef) and last in names.enum_bases:
            return PinType(last, "enum")
        return PinType(last, "object", link=self._declaration(dotted))

    def _declaration(self, dotted: str) -> str | None:
        parameter = self.system.type_parameters.find(self.module, dotted)
        if parameter is not None:
            return parameter.id
        constant = self.system.workspace.constant(self.module, dotted)
        return f"c:{constant.path}:{constant.name}" if constant is not None else None

    def _read(self, node: m.TypeExpr | None) -> PinType:
        if isinstance(node, m.TypeLiteral):
            return self._literal(node)
        if isinstance(node, m.TypeUnion):
            return self._union(node.members)
        if isinstance(node, m.TypeGroup):
            members = tuple(self._read(member) for member in node.members)
            return PinType("", "list", args=members, form="group", holds="fixed")
        if isinstance(node, m.TypeFunction):
            parts = [*node.parameters, node.returns]
            return PinType(
                "",
                "callable",
                args=tuple(self._read(part) for part in parts),
                form="function",
                labels=tuple(node.labels),
            )
        if isinstance(node, m.TypeName):
            if node.args:
                return self._subscripted(node)
            return self.named(node.dotted) if node.dotted else UNKNOWN
        if isinstance(node, m.TypeOther):
            if node.label is not None:
                return PinType(node.label, node.cat) if node.label != "Any" else UNKNOWN
            return PinType(clean_label(self.module.language.text(node)), node.cat)
        return UNKNOWN

    def _literal(self, node: m.TypeLiteral) -> PinType:
        if node.value is None:
            return literal_type(None)
        if node.value is ...:
            return REST
        if not isinstance(node.value, str):
            return UNKNOWN
        if node.parsed is None:
            return PinType(node.value, "object")
        return self._read(node.parsed)

    def _subscripted(self, node: m.TypeName) -> PinType:
        last = node.dotted.rsplit(".", 1)[-1]
        names = self.names
        if last in names.literal:
            return self._choice(last, node.args)
        if last in names.guards:
            return PinType("bool", "bool")
        if last in names.union:
            return self._union(node.args)
        if last in names.transparent and len(node.args) > 1:
            return self._read(node.args[0])
        args = tuple(self._read(argument) for argument in node.args)
        if last in names.optional:
            return replace(args[0], opt=True)
        if last in names.transparent or last in names.awaitables:
            return PinType(last, unwrapped(args[-1]).cat, args=args, form="wrapper")
        base = self.named(node.dotted) if node.dotted else UNKNOWN
        if last in names.lists or last in names.maps:
            category = "list" if last in names.lists else "map"
            return replace(base, cat=category, args=args, holds=self._holds(last, args))
        return replace(base, args=args)

    def _holds(self, name: str, args: tuple[PinType, ...]) -> Holding:
        names = self.names
        if name in names.tuples and REST not in args:
            return "fixed"
        if name in names.tuples or name in names.sequences:
            return "each"
        return "keyed" if name in names.mappings and len(args) == 2 else "nothing"

    def _choice(self, name: str, options: list[m.TypeExpr]) -> PinType:
        values = [
            option.value for option in options if isinstance(option, m.TypeLiteral)
        ]
        category = literal_type(values[0]).cat if values else "any"
        shown = tuple(
            PinType(
                (
                    str(option.value)
                    if isinstance(option, m.TypeLiteral)
                    else clean_label(self.module.language.text(option))
                ),
                category,
            )
            for option in options
        )
        return PinType(name, category, args=shown)

    def _union(self, members: list[m.TypeExpr]) -> PinType:
        pins = [self._read(member) for member in members]
        present = [pin for pin in pins if pin.cat != "none"]
        if not present:
            return literal_type(None)
        whole = union_of(present)
        return replace(whole, opt=True) if len(present) < len(pins) else whole


def _base_name(label: str) -> str:
    return label.split("[")[0].rsplit(".", 1)[-1]


def _has_struct_decorator(node: m.ClassDecl, names: TypeNames) -> bool:
    for decorator in node.decorators:
        target = decorator.func if isinstance(decorator, m.Call) else decorator
        name = m.dotted_name(target)
        if name and name.rsplit(".", 1)[-1] in names.struct_decorators:
            return True
    return False
