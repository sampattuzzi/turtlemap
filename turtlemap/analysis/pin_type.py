from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, replace
from typing import Any, Literal

from turtlemap.analysis.workspace.parsed import SymbolRef
from turtlemap.languages.language import Profile, Spelling

Form = Literal["named", "union", "group", "function", "wrapper"]
Holding = Literal["nothing", "each", "keyed", "fixed"]

_Piece = tuple[str, str | None]


@dataclass(frozen=True)
class PinType:
    name: str
    cat: str
    opt: bool = False
    ref: SymbolRef | None = None
    link: str | None = None
    args: tuple["PinType", ...] = ()
    form: Form = "named"
    holds: Holding = "nothing"
    labels: tuple[str, ...] = ()
    also: tuple[SymbolRef, ...] = ()

    @property
    def owner(self) -> SymbolRef | None:
        if self.cat == "class" and self.ref is None and self.args:
            return self.args[0].ref
        return self.ref

    def text(self, spelling: Spelling) -> str:
        return "".join(text for text, _ in _pieces(self, spelling))

    def walk(self) -> Iterator["PinType"]:
        yield self
        for argument in self.args:
            yield from argument.walk()

    def to_json(self, spelling: Spelling) -> dict[str, Any]:
        pieces = _run_together(_pieces(self, spelling))
        out: dict[str, Any] = {
            "label": "".join(text for text, _ in pieces),
            "cat": self.cat,
        }
        if self.opt:
            out["opt"] = True
        if self.owner is not None:
            out["ref"] = self.owner.to_json()
        if self.also:
            out["also"] = [ref.to_json() for ref in self.also]
        if any(link is not None for _, link in pieces) and (
            len(pieces) > 1 or self.owner is None
        ):
            out["parts"] = [
                [text, link] if link is not None else text for text, link in pieces
            ]
        return out


UNKNOWN = PinType("Any", "any")
REST = PinType("...", "any")
STR = PinType("str", "str")


def literal_type(value: object) -> PinType:
    if isinstance(value, bool):
        return PinType("bool", "bool")
    if isinstance(value, int):
        return PinType("int", "int")
    if isinstance(value, float):
        return PinType("float", "float")
    if isinstance(value, str):
        return STR
    if isinstance(value, bytes):
        return PinType("bytes", "bytes")
    if value is None:
        return PinType("None", "none")
    return UNKNOWN


def class_of(profile: Profile, instance: PinType) -> PinType:
    return PinType(profile.class_label, "class", args=(instance,))


def union_of(members: list[PinType]) -> PinType:
    if not members:
        return UNKNOWN
    if len(members) == 1:
        return members[0]
    categories = {member.cat for member in members}
    category = categories.pop() if len(categories) == 1 else "any"
    return PinType("", category, args=tuple(members), form="union")


def tuple_of(profile: Profile, parts: tuple[PinType, ...]) -> PinType:
    return PinType(
        profile.tuple_name,
        "list",
        args=parts,
        form="named" if profile.tuple_name else "group",
        holds="fixed",
    )


def container(name: str, category: str, args: tuple[PinType, ...]) -> PinType:
    if all(argument == UNKNOWN for argument in args):
        return PinType(name, category)
    return PinType(
        name, category, args=args, holds="keyed" if len(args) == 2 else "each"
    )


def gathered_arguments(profile: Profile, each: PinType) -> PinType:
    if not profile.tuple_name:
        return replace(each, cat="list") if each == UNKNOWN else each
    return PinType(profile.tuple_name, "list", args=(each, REST), holds="each")


def gathered_keywords(profile: Profile, each: PinType) -> PinType:
    return PinType(profile.keywords_name, "map", args=(STR, each), holds="keyed")


def unwrapped(pin: PinType) -> PinType:
    while pin.form == "wrapper":
        pin = replace(pin.args[-1], opt=pin.opt or pin.args[-1].opt)
    return pin


def members_of(pin: PinType) -> tuple[PinType, ...]:
    if pin.form != "union":
        return (pin,)
    return tuple(
        replace(member, opt=pin.opt or member.opt)
        for argument in pin.args
        for member in members_of(unwrapped(argument))
    )


def substituted(pin: PinType, given: Mapping[str, PinType]) -> PinType:
    if not given:
        return pin
    if pin.link is not None and pin.link in given:
        found = given[pin.link]
        return replace(found, opt=pin.opt or found.opt)
    if not pin.args:
        return pin
    args = tuple(substituted(argument, given) for argument in pin.args)
    if args == pin.args:
        return pin
    if pin.form == "union":
        whole = union_of(list(dict.fromkeys(args)))
        return replace(whole, opt=pin.opt or whole.opt)
    return replace(pin, args=args)


def _pieces(pin: PinType, spelling: Spelling) -> Iterator[_Piece]:
    if not pin.opt:
        yield from _FORMS[pin.form](pin, spelling)
        return
    before, after = spelling.optional
    yield before, None
    yield from _FORMS[pin.form](pin, spelling)
    yield after, None


def _named(pin: PinType, spelling: Spelling) -> Iterator[_Piece]:
    if pin.name in spelling.arrays and len(pin.args) == 1:
        yield from _array(pin.args[0], spelling)
        return
    link = f"cls:{pin.ref.path}:{pin.ref.sym}" if pin.ref is not None else pin.link
    name = pin.name if link is not None else spelling.names.get(pin.name, pin.name)
    yield name, link
    if pin.args:
        before, after = spelling.arguments
        yield before, None
        yield from _between(pin.args, ", ", spelling)
        yield after, None


def _array(each: PinType, spelling: Spelling) -> Iterator[_Piece]:
    grouped = each.opt or each.form in ("union", "function")
    if grouped:
        yield "(", None
    yield from _pieces(each, spelling)
    yield ")[]" if grouped else "[]", None


def _union(pin: PinType, spelling: Spelling) -> Iterator[_Piece]:
    yield from _between(pin.args, " | ", spelling)


def _group(pin: PinType, spelling: Spelling) -> Iterator[_Piece]:
    yield "[", None
    yield from _between(pin.args, ", ", spelling)
    yield "]", None


def _function(pin: PinType, spelling: Spelling) -> Iterator[_Piece]:
    *parameters, result = pin.args
    yield f"{pin.name}(", None
    for index, label in enumerate(pin.labels):
        yield f"{', ' if index else ''}{label}", None
        if index < len(parameters):
            yield ": ", None
            yield from _pieces(parameters[index], spelling)
    yield ") ⇒ ", None
    yield from _pieces(result, spelling)


def _between(
    pins: tuple[PinType, ...], separator: str, spelling: Spelling
) -> Iterator[_Piece]:
    for index, pin in enumerate(pins):
        if index:
            yield separator, None
        yield from _pieces(pin, spelling)


def _run_together(pieces: Iterator[_Piece]) -> list[_Piece]:
    out: list[_Piece] = []
    for text, link in pieces:
        if link is None and out and out[-1][1] is None:
            out[-1] = (out[-1][0] + text, None)
        elif text:
            out.append((text, link))
    return out


_FORMS: dict[Form, Callable[[PinType, Spelling], Iterator[_Piece]]] = {
    "named": _named,
    "union": _union,
    "group": _group,
    "function": _function,
    "wrapper": _named,
}
