from collections.abc import Iterable
from dataclasses import dataclass, field, replace

from turtlemap.analysis import model as m
from turtlemap.analysis.types import UNKNOWN, Annotation, PinType, TypeSystem
from turtlemap.analysis.workspace.parsed import ParsedModule

_MOST_ALTERNATIVES = 8


@dataclass(frozen=True)
class Kind:
    type: PinType
    annotation: Annotation | None = field(default=None, compare=False, repr=False)
    returns: "tuple[Kind, ...] | None" = field(default=None, compare=False, repr=False)
    is_async: bool = field(default=False, compare=False, repr=False)
    is_bare: bool = field(default=False, compare=False, repr=False)


Kinds = tuple[Kind, ...]


def known(pin: PinType, annotation: Annotation | None = None) -> Kinds:
    return () if pin == UNKNOWN else (Kind(pin, annotation),)


def main_type(kinds: Kinds) -> PinType:
    return kinds[0].type if kinds else UNKNOWN


def joined(alternatives: Iterable[Kinds]) -> Kinds:
    found: dict[PinType, Kind] = {}
    for kinds in alternatives:
        for kind in kinds:
            plain = replace(kind.type, opt=False)
            earlier = found.get(plain)
            if earlier is None or (kind.type.opt and not earlier.type.opt):
                found[plain] = kind
    best_known_first = sorted(found.values(), key=lambda kind: _vagueness(kind.type))
    return _absent_as_optional(tuple(best_known_first)[:_MOST_ALTERNATIVES])


def element_of(types: TypeSystem, kinds: Kinds) -> Kinds:
    return joined(_element(types, kind) for kind in kinds)


def item_of(types: TypeSystem, kinds: Kinds, key: m.Expr) -> Kinds:
    if isinstance(key, m.Slice):
        return kinds
    return joined(_item(types, kind, key) for kind in kinds)


def filled(types: TypeSystem, kinds: Kinds, declared: Kinds) -> Kinds:
    if not declared or not any(kind.is_bare for kind in kinds):
        return kinds
    holding = {
        kind.type.cat: _annotated(
            types, _unwrapped(*kind.annotation), kind.annotation[1]
        )
        for kind in declared
        if kind.annotation is not None and _container(kind) is not None
    }
    return joined(
        holding.get(kind.type.cat, (kind,)) if kind.is_bare else (kind,)
        for kind in kinds
    )


def _vagueness(pin: PinType) -> int:
    if pin.cat == "any":
        return 2
    return 1 if pin.cat == "object" and pin.ref is None else 0


def _absent_as_optional(kinds: Kinds) -> Kinds:
    present = tuple(kind for kind in kinds if kind.type.cat != "none")
    if not present or len(present) == len(kinds):
        return kinds
    return tuple(replace(kind, type=replace(kind.type, opt=True)) for kind in present)


def _element(types: TypeSystem, kind: Kind) -> Kinds:
    found = _container(kind)
    if found is None:
        return _held(types, kind) if kind.type.cat == "list" else ()
    annotation, module, base = found
    names = module.language.profile.types
    if base in names.sequences or base in names.mappings or base in names.tuples:
        return _annotated(types, annotation.args[0], module)
    return _held(types, kind) if kind.type.cat == "list" else ()


def _item(types: TypeSystem, kind: Kind, key: m.Expr) -> Kinds:
    found = _container(kind)
    if found is None:
        return _held(types, kind)
    annotation, module, base = found
    names = module.language.profile.types
    arguments = annotation.args
    if base in names.mappings and len(arguments) == 2:
        return _annotated(types, arguments[1], module)
    if base in names.sequences:
        return _annotated(types, arguments[0], module)
    if base in names.tuples:
        if len(arguments) == 2 and isinstance(arguments[1], m.TypeLiteral):
            return _annotated(types, arguments[0], module)
        position = _position(key)
        if position is not None and -len(arguments) <= position < len(arguments):
            return _annotated(types, arguments[position], module)
        return ()
    return _held(types, kind)


def _held(types: TypeSystem, kind: Kind) -> Kinds:
    held = kind.type.items
    return known(types.class_type(held)) if held is not None else ()


def _annotated(
    types: TypeSystem, annotation: m.TypeExpr, module: ParsedModule
) -> Kinds:
    return known(types.resolver(module).annotation(annotation), (annotation, module))


def _container(kind: Kind) -> tuple[m.TypeName, ParsedModule, str] | None:
    if kind.annotation is None:
        return None
    annotation, module = kind.annotation
    plain = _unwrapped(annotation, module)
    if not isinstance(plain, m.TypeName) or not plain.args:
        return None
    return plain, module, _last(plain.dotted)


def _unwrapped(annotation: m.TypeExpr, module: ParsedModule) -> m.TypeExpr:
    names = module.language.profile.types
    if isinstance(annotation, m.TypeLiteral) and annotation.parsed is not None:
        return _unwrapped(annotation.parsed, module)
    if isinstance(annotation, m.TypeUnion):
        present = [part for part in annotation.members if not _is_none(part)]
        if len(present) == 1:
            return _unwrapped(present[0], module)
    if isinstance(annotation, m.TypeName) and annotation.args:
        base = _last(annotation.dotted)
        if base in names.optional or base in names.transparent:
            return _unwrapped(annotation.args[0], module)
    return annotation


def _is_none(annotation: m.TypeExpr) -> bool:
    return isinstance(annotation, m.TypeLiteral) and annotation.value is None


def _position(key: m.Expr) -> int | None:
    if isinstance(key, m.Literal) and isinstance(key.value, int):
        return key.value
    if (
        isinstance(key, m.Unary)
        and key.op == "-"
        and isinstance(key.operand, m.Literal)
        and isinstance(key.operand.value, int)
    ):
        return -key.operand.value
    return None


def _last(dotted: str) -> str:
    return dotted.rsplit(".", 1)[-1]
