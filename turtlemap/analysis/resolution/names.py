from collections.abc import Iterable
from dataclasses import dataclass, replace

from turtlemap.analysis.kinds import Kind, Kinds, known
from turtlemap.analysis.resolution.declarations import Declarations
from turtlemap.analysis.pin_type import PinType
from turtlemap.analysis.workspace.parsed import (
    ConstantRef,
    ExternalRef,
    ParsedModule,
    Resolved,
    SymbolRef,
)

CALLABLE = PinType("Callable", "callable")


@dataclass(frozen=True)
class GlobalName:
    dotted: str
    resolved: Resolved | None
    kinds: Kinds
    is_builtin: bool = False
    is_class: bool = False
    constant: ConstantRef | None = None
    link: str | None = None

    @property
    def is_whole(self) -> bool:
        return not isinstance(self.resolved, SymbolRef) or (
            "." not in self.dotted
            or self.dotted.rsplit(".", 1)[-1] == self.resolved.sym.rsplit(".", 1)[-1]
        )


class GlobalNames:
    def __init__(self, declarations: Declarations, module: ParsedModule) -> None:
        self.declarations = declarations
        self.module = module
        self._profile = module.language.profile
        self._found: dict[str, GlobalName] = {}

    def find(self, dotted: str) -> GlobalName:
        found = self._found.get(dotted)
        if found is None:
            constant = self.declarations.workspace.constant(self.module, dotted)
            found = replace(self._find(dotted), constant=constant)
            self._found[dotted] = found
        return found

    def found(self) -> Iterable[GlobalName]:
        return self._found.values()

    def starts_at_variable(self, dotted: str) -> bool:
        return starts_at_variable(self.module, dotted)

    def _find(self, dotted: str) -> GlobalName:
        head = dotted.split(".")[0]
        if self._is_builtin(head):
            is_class = head in self._profile.builtin_classes
            pin = PinType(head, "class") if is_class else CALLABLE
            return GlobalName(dotted, None, (Kind(pin),), is_builtin=True)
        if self.starts_at_variable(dotted):
            if head != dotted:
                return GlobalName(dotted, None, ())
            return GlobalName(
                dotted, None, self.declarations.variable(self.module, head)
            )
        resolved = self.declarations.workspace.resolve(self.module, dotted)
        if isinstance(resolved, SymbolRef):
            is_class = self.declarations.workspace.parsed_class(resolved) is not None
            kinds = self._symbol_kinds(dotted, resolved)
            return GlobalName(dotted, resolved, kinds, is_class=is_class)
        if isinstance(resolved, ExternalRef):
            return GlobalName(dotted, resolved, _external_kinds(dotted))
        return GlobalName(dotted, resolved, ())

    def _is_builtin(self, head: str) -> bool:
        return (
            head in self._profile.builtin_names
            and head not in self.module.imports
            and head not in self.module.top_level
            and head not in self.module.variables
        )

    def _symbol_kinds(self, dotted: str, ref: SymbolRef) -> Kinds:
        if self.declarations.workspace.parsed_class(ref) is None:
            return (Kind(CALLABLE),)
        class_type = self.declarations.types.class_type(ref)
        if GlobalName(dotted, ref, ()).is_whole:
            return (Kind(replace(class_type, cat="class")),)
        return known(class_type) if class_type.cat == "enum" else ()


def starts_at_variable(module: ParsedModule, dotted: str) -> bool:
    head = dotted.split(".")[0]
    return (
        head in module.variables
        and head not in module.imports
        and dotted not in module.functions
        and dotted not in module.classes
    )


def _external_kinds(dotted: str) -> Kinds:
    last = dotted.rsplit(".", 1)[-1]
    if not last[:1].isupper():
        return ()
    return known(PinType(last, "any" if last.isupper() else "class"))
