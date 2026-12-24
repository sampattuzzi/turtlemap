from collections.abc import Mapping
from dataclasses import replace
from typing import TYPE_CHECKING

from turtlemap.analysis import model as m
from turtlemap.analysis.pin_type import PinType, substituted
from turtlemap.analysis.workspace.parsed import SymbolRef
from turtlemap.analysis.workspace.reads import Keys

if TYPE_CHECKING:
    from turtlemap.analysis.types import TypeSystem

_DEEPEST = 16


class Generics:
    def __init__(self, types: "TypeSystem") -> None:
        self._types = types
        self._bases: dict[SymbolRef, tuple[tuple[PinType, ...], Keys]] = {}

    def bases(self, ref: SymbolRef) -> tuple[PinType, ...]:
        return self._types.workspace.reads.remembered(
            self._bases, ref, lambda: self._find_bases(ref)
        )

    def parameters(self, ref: SymbolRef) -> tuple[str, ...]:
        module = self._types.workspace.module(ref.path)
        if module is None:
            return ()
        bases = self.bases(ref)
        declaring = module.language.profile.types.parameter_bases
        listed = [base for base in bases if base.name in declaring and base.args]
        return tuple(
            dict.fromkeys(
                pin.link
                for base in listed or bases
                for pin in base.walk()
                if pin.link is not None and pin.link.startswith("tv:")
            )
        )

    def given(self, holder: PinType) -> Mapping[str, PinType]:
        if holder.ref is None or not holder.args:
            return {}
        return dict(zip(self.parameters(holder.ref), holder.args))

    def inherited(self, ref: SymbolRef, ancestor: SymbolRef) -> Mapping[str, PinType]:
        return self._reaching(ref, ancestor, 0) or {}

    def container(self, pin: PinType, depth: int = 0) -> PinType | None:
        if pin.holds != "nothing":
            return pin
        if pin.ref is None or pin.cat == "class" or depth > _DEEPEST:
            return None
        if not pin.args and self.parameters(pin.ref):
            return None
        given = self.given(pin)
        for base in self.bases(pin.ref):
            found = self.container(substituted(base, given), depth + 1)
            if found is not None:
                return found
        return None

    def _reaching(
        self, ref: SymbolRef, ancestor: SymbolRef, depth: int
    ) -> Mapping[str, PinType] | None:
        if ref == ancestor:
            return {}
        if depth > _DEEPEST:
            return None
        for base in self.bases(ref):
            if base.ref is None:
                continue
            found = self._reaching(base.ref, ancestor, depth + 1)
            if found is None:
                continue
            given = self.given(base)
            if base.ref == ancestor:
                return given
            return {name: substituted(pin, given) for name, pin in found.items()}
        return None

    def _find_bases(self, ref: SymbolRef) -> tuple[PinType, ...]:
        parsed = self._types.workspace.parsed_class(ref)
        module = self._types.workspace.module(ref.path)
        if parsed is None or module is None:
            return ()
        resolver = self._types.resolver(module)
        found = self._types.workspace.base_classes(ref)
        return tuple(
            (
                replace(pin, ref=resolved)
                if isinstance(resolved, SymbolRef)
                and self._types.workspace.parsed_class(resolved) is not None
                else pin
            )
            for base, (_, resolved) in zip(parsed.node.bases, found)
            for pin in [resolver.annotation(as_annotation(base))]
        )


def as_annotation(expression: m.Expr) -> m.TypeExpr:
    line, end, origin = expression.line, expression.end_line, expression.origin
    if isinstance(expression, m.Literal):
        value = expression.value
        if isinstance(value, str) and value.isidentifier():
            return m.TypeName(line, end, value, origin=origin)
        return m.TypeLiteral(line, end, value, origin=origin)
    if isinstance(expression, m.Sequence):
        members = [as_annotation(element) for element in expression.elements]
        return m.TypeGroup(line, end, members, origin=origin)
    if isinstance(expression, m.Subscript):
        index = expression.index
        several = isinstance(index, m.Sequence) and index.kind == "tuple"
        parts = index.elements if several and isinstance(index, m.Sequence) else [index]
        return m.TypeName(
            line,
            end,
            m.dotted_name(expression.value) or "",
            [as_annotation(part) for part in parts],
            origin=origin,
        )
    dotted = m.dotted_name(expression)
    if dotted is not None:
        return m.TypeName(line, end, dotted, origin=origin)
    return m.TypeOther(line, end, value=expression, origin=origin)
