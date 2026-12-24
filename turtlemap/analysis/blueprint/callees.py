from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from turtlemap.analysis import model as m
from turtlemap.analysis.blueprint.values import Signature, Value
from turtlemap.analysis.resolution.resolved import ResolvedFunction
from turtlemap.analysis.resolution.shapes import CallShape
from turtlemap.analysis.types import UNKNOWN, PinType
from turtlemap.analysis.workspace.parsed import (
    ExternalRef,
    ParsedModule,
    Resolved,
    SymbolRef,
)
from turtlemap.languages.language import Profile

CHOSEN_CLASS = "class"
FUNCTION_PIN = "function"


@dataclass
class Callee:
    kind: str
    title: str
    pure: bool
    result: PinType = UNKNOWN
    target: SymbolRef | None = None
    runs: SymbolRef | None = None
    external: str | None = None
    receiver: Value | None = None
    receiver_name: str = ""
    parameters: tuple[str, ...] = ()
    vararg: str | None = None
    parameter_types: Mapping[str, PinType] = field(default_factory=dict)
    note: str | None = None
    is_async: bool = False


class Callees:
    def __init__(self, facts: ResolvedFunction, module: ParsedModule) -> None:
        self._facts = facts
        self._module = module
        self._profile = module.language.profile

    def local(self, call: m.Call, name: str, value: Value) -> Callee:
        made = self._target(call)
        if isinstance(made, SymbolRef):
            constructor = self._constructor(call, made)
            if value.node is None or name in self._profile.receiver_names:
                return constructor
            return replace(
                constructor,
                title=f"Make {name}",
                receiver=value,
                receiver_name=CHOSEN_CLASS,
            )
        return Callee("ext", name, pure=False, receiver=value, receiver_name=name)

    def closure(
        self, call: m.Call, name: str, value: Value, signature: Signature
    ) -> Callee:
        return Callee(
            "call",
            "Call" if signature.anonymous else name,
            pure=False,
            result=self._facts.type_of(call),
            receiver=value,
            receiver_name=FUNCTION_PIN,
            parameters=signature.parameters,
            is_async=signature.is_async,
        )

    def global_callee(self, call: m.Call, dotted: str) -> Callee:
        if "." in dotted and self._facts.starts_at_variable(dotted):
            receiver, _, method = dotted.rpartition(".")
            assert isinstance(call.func, m.Member)
            held = Value(self._facts.type_of(call.func.value), literal=receiver)
            return self._method(
                call,
                self.receiver_title(dotted),
                held,
                pure=method in self._profile.pure_methods,
            )
        pure = self._is_pure(dotted)
        name = self._facts.name(dotted)
        found = self._target(call)
        if isinstance(found, SymbolRef) and name.is_whole:
            if name.is_class:
                return self._constructor(call, found)
            return self._function(call, "call", dotted, found, pure=pure)
        result = self._facts.type_of(call)
        if isinstance(found, ExternalRef):
            external = external_name(found)
            return Callee("ext", dotted, pure=pure, external=external, result=result)
        return Callee(
            "ext",
            dotted,
            pure=pure,
            parameters=(
                self._profile.builtin_parameters.get(dotted, ())
                if name.is_builtin
                else ()
            ),
            result=result,
        )

    def method(self, call: m.Call, function: m.Member, receiver: Value) -> Callee:
        return self._method(
            call,
            self.receiver_title(self._module.language.text(function), function.value),
            receiver,
            pure=function.attr in self._profile.pure_methods,
        )

    def _method(
        self, call: m.Call, title: str, receiver: Value, *, pure: bool
    ) -> Callee:
        found = self._target(call)
        if isinstance(found, SymbolRef):
            return replace(
                self._function(call, "method", title, found, pure=pure),
                receiver=receiver,
            )
        return Callee(
            "method",
            title,
            pure=pure,
            result=self._facts.type_of(call),
            receiver=receiver,
        )

    def _constructor(self, call: m.Call, ref: SymbolRef) -> Callee:
        shape = self._shape(call)
        name = ref.sym.rsplit(".", 1)[-1]
        return Callee(
            "make",
            f"Make {name}",
            pure=True,
            result=self._facts.type_of(call),
            target=ref,
            runs=shape.runs,
            parameters=shape.parameters,
            vararg=shape.vararg,
            parameter_types=shape.parameter_types,
        )

    def _function(
        self,
        call: m.Call,
        kind: str,
        title: str,
        ref: SymbolRef,
        *,
        pure: bool,
    ) -> Callee:
        shape = self._shape(call)
        return Callee(
            kind,
            title,
            pure=pure,
            result=self._facts.type_of(call),
            target=ref,
            parameters=shape.parameters,
            vararg=shape.vararg,
            parameter_types=shape.parameter_types,
            is_async=shape.is_async,
        )

    def _target(self, call: m.Call) -> Resolved | None:
        found = self._facts.call(call)
        return found.target if found is not None else None

    def _shape(self, call: m.Call) -> CallShape:
        found = self._facts.call(call)
        return found.shape if found is not None else CallShape()

    def _is_pure(self, dotted: str) -> bool:
        name = self._facts.name(dotted)
        if isinstance(name.resolved, SymbolRef):
            return name.is_class and name.is_whole
        if isinstance(name.resolved, ExternalRef):
            return _external_is_pure(self._profile, external_name(name.resolved))
        return (
            name.is_builtin
            and dotted in self._profile.builtin_names
            and (dotted in self._profile.pure_builtins or dotted[:1].isupper())
        )

    def receiver_title(self, text: str, receiver: m.Expr | None = None) -> str:
        if receiver is not None and self.is_super_call(receiver):
            call = "()" if isinstance(receiver, m.Call) else ""
            return f"{self._profile.super_name}{call}.{text.rsplit('.', 1)[-1]}"
        if receiver is not None and m.dotted_name(receiver) is None:
            return text.rsplit(".", 1)[-1]
        parts = text.split(".")
        return ".".join(parts[-2:])

    def is_super_call(self, expression: m.Expr) -> bool:
        if isinstance(expression, m.Call):
            expression = expression.func
        return (
            isinstance(expression, m.Name) and expression.id == self._profile.super_name
        )


def external_name(resolved: ExternalRef) -> str:
    return f"{resolved.module}.{resolved.name}" if resolved.name else resolved.module


def _external_is_pure(profile: Profile, external: str) -> bool:
    return (
        external in profile.pure_externals
        or external.split(".")[0] in profile.pure_external_modules
        or external.rsplit(".", 1)[-1][:1].isupper()
    )
