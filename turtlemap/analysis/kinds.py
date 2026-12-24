from collections.abc import Iterable
from dataclasses import dataclass, field, replace

from turtlemap.analysis import model as m
from turtlemap.analysis.pin_type import (
    UNKNOWN,
    PinType,
    container,
    members_of,
    tuple_of,
    unwrapped,
)
from turtlemap.analysis.types import TypeSystem
from turtlemap.languages.language import Profile

_MOST_ALTERNATIVES = 8


@dataclass(frozen=True)
class Kind:
    type: PinType
    returns: "tuple[Kind, ...] | None" = field(default=None, compare=False, repr=False)
    is_async: bool = field(default=False, compare=False, repr=False)
    is_bare: bool = field(default=False, compare=False, repr=False)


Kinds = tuple[Kind, ...]


def known(pin: PinType) -> Kinds:
    return () if pin == UNKNOWN else (Kind(pin),)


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


def holders(kinds: Kinds) -> list[PinType]:
    return [member for kind in kinds for member in members_of(kind.type)]


def element_of(types: TypeSystem, kinds: Kinds) -> Kinds:
    return joined(_element(types, holder) for holder in holders(kinds))


def item_of(types: TypeSystem, kinds: Kinds, key: m.Expr) -> Kinds:
    if isinstance(key, m.Slice):
        return kinds
    return joined(_item(types, holder, _position(key)) for holder in holders(kinds))


def part_of(types: TypeSystem, kinds: Kinds, position: int) -> Kinds:
    return joined(
        (
            _element(types, holder)
            if holder.cat == "map"
            else _item(types, holder, position)
        )
        for holder in holders(kinds)
    )


def entries_of(
    types: TypeSystem, profile: Profile, kinds: Kinds, method: str, *, sure: bool
) -> Kinds:
    wanted = profile.entry_methods.get(method)
    if wanted is None:
        return ()
    found: list[Kinds] = []
    for holder in holders(kinds):
        whole = types.generics.container(holder)
        if whole is None or whole.holds != "keyed":
            continue
        key, value = whole.args
        if wanted == "pairs":
            found.append(_several(tuple_of(profile, (key, value))))
        elif wanted in ("keys", "values"):
            found.append(_several(key if wanted == "keys" else value))
        else:
            absent = wanted == "value if present" and not sure
            plain = unwrapped(value)
            found.append(known(replace(plain, opt=True) if absent else plain))
    return joined(found)


def filled(kinds: Kinds, declared: Kinds) -> Kinds:
    holding = {
        pin.cat: known(replace(pin, opt=False))
        for pin in holders(declared)
        if pin.holds != "nothing"
    }
    return joined(
        holding.get(kind.type.cat, (kind,)) if kind.is_bare else (kind,)
        for kind in kinds
    )


def _vagueness(pin: PinType) -> int:
    if pin.cat == "any" and pin.form != "union":
        return 2
    if pin.cat in ("list", "map") and pin.ref is None and not pin.args:
        return 1
    return 1 if pin.cat == "object" and pin.ref is None else 0


def _absent_as_optional(kinds: Kinds) -> Kinds:
    present = tuple(kind for kind in kinds if kind.type.cat != "none")
    if not present or len(present) == len(kinds):
        return kinds
    return tuple(replace(kind, type=replace(kind.type, opt=True)) for kind in present)


def _element(types: TypeSystem, holder: PinType) -> Kinds:
    whole = types.generics.container(holder)
    if whole is None:
        return ()
    if whole.holds == "fixed":
        return joined(known(unwrapped(part)) for part in whole.args)
    return known(unwrapped(whole.args[0]))


def _item(types: TypeSystem, holder: PinType, position: int | None) -> Kinds:
    whole = types.generics.container(holder)
    if whole is None:
        return ()
    if whole.holds == "keyed":
        return known(unwrapped(whole.args[1]))
    if whole.holds == "each":
        return known(unwrapped(whole.args[0]))
    if position is None or not -len(whole.args) <= position < len(whole.args):
        return ()
    return known(unwrapped(whole.args[position]))


def _several(each: PinType) -> Kinds:
    return (Kind(container("Iterable", "list", (each,))),)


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
