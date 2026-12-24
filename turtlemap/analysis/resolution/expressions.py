from collections.abc import Callable, Iterable, Sequence
from dataclasses import replace
from typing import Protocol, TypeVar

from turtlemap.analysis import model as m
from turtlemap.analysis.generics import as_annotation
from turtlemap.analysis.kinds import (
    Kind,
    Kinds,
    element_of,
    entries_of,
    filled,
    holders,
    item_of,
    joined,
    known,
    main_type,
    part_of,
)
from turtlemap.analysis.pin_type import (
    STR,
    UNKNOWN,
    PinType,
    class_of,
    container,
    literal_type,
    tuple_of,
    union_of,
    unwrapped,
)
from turtlemap.analysis.resolution.declarations import Declarations
from turtlemap.analysis.resolution.facts import Facts
from turtlemap.analysis.resolution.targets import FieldRef
from turtlemap.analysis.resolution.scope import Scope
from turtlemap.analysis.workspace.parsed import ParsedModule, Resolved, SymbolRef
from turtlemap.languages.language import ComprehensionShape

BOOL = PinType("bool", "bool")

_MOST_HELD = 3

_Expression = TypeVar("_Expression", bound=m.Expr)
_Handler = Callable[["Expressions", m.Expr], Kinds]


class Bodies(Protocol):
    def function(self, function: m.Function) -> Kinds: ...

    def statement(self, statement: m.Stmt) -> None: ...


class Expressions:
    def __init__(
        self,
        declarations: Declarations,
        module: ParsedModule,
        owner: SymbolRef | None,
        facts: Facts,
        scope: Scope,
        bodies: Bodies,
    ) -> None:
        self.scope = scope
        self._declarations = declarations
        self._types = declarations.types
        self._module = module
        self._profile = module.language.profile
        self._owner = owner
        self._facts = facts
        self._names = facts.names
        self._bodies = bodies

    def value(self, expression: m.Expr) -> Kinds:
        handler = _HANDLERS.get(type(expression))
        kinds = (
            handler(self, expression)
            if handler is not None
            else self._parts(expression)
        )
        self._facts.record(expression, kinds)
        return kinds

    def visit(self, nodes: Iterable[m.Node]) -> None:
        for node in nodes:
            if isinstance(node, m.Expr):
                self.value(node)
            elif isinstance(node, m.Stmt):
                self._bodies.statement(node)
            elif isinstance(node, m.TypeName):
                self._type_name(node)
                self.visit(m.children(node))
            else:
                self.visit(m.children(node))

    def bind(self, target: m.Expr, kinds: Kinds) -> None:
        if isinstance(target, m.Name):
            owner = self.scope.owner(target.id)
            if owner is None:
                self._names.find(target.id)
            else:
                declared = owner.declared.get(target.id, ())
                kinds = filled(kinds, declared)
            self.scope.bind(target.id, kinds)
            self._facts.record(target, kinds or self.scope.value(target.id) or ())
        elif isinstance(target, m.Spread):
            self.bind(target.value, ())
        elif isinstance(target, m.Sequence):
            starred = next(
                (
                    index
                    for index, element in enumerate(target.elements)
                    if isinstance(element, m.Spread)
                ),
                len(target.elements),
            )
            for index, element in enumerate(target.elements):
                position = index if index < starred else index - len(target.elements)
                self.bind(element, part_of(self._types, kinds, position))
        else:
            self.value(target)

    def _parts(self, expression: m.Expr) -> Kinds:
        self.visit(m.children(expression))
        return ()

    def _made(self, expression: m.Expr, made: PinType) -> Kinds:
        self.visit(m.children(expression))
        return (Kind(made),)

    def _name(self, name: m.Name) -> Kinds:
        local = self.scope.value(name.id)
        if local is not None:
            return local
        if not name.store:
            self._refer_to_global(name, name.id)
        return self._names.find(name.id).kinds

    def _refer_to_global(self, node: m.Node, dotted: str) -> None:
        name = self._names.find(dotted)
        if name.constant is not None:
            self._facts.refer(node, "reads", name.constant)
        elif isinstance(name.resolved, SymbolRef):
            self._facts.refer(node, "uses", name.resolved)

    def _type_name(self, node: m.TypeName) -> None:
        head = node.dotted.split(".")[0]
        if self.scope.owner(head) is not None:
            return
        parameter = self._declarations.type_parameters.find(self._module, node.dotted)
        if parameter is not None:
            self._facts.refer(node, "uses", parameter)
            return
        constant = self._declarations.workspace.constant(
            self._module, node.dotted
        ) or self._declarations.workspace.constant(self._module, head)
        if constant is not None:
            self._facts.refer(node, "reads", constant)
            return
        resolved = self._declarations.workspace.resolve(self._module, node.dotted)
        if isinstance(resolved, SymbolRef):
            self._facts.refer(node, "uses", resolved)

    def _global_path(self, member: m.Member) -> str | None:
        dotted = m.dotted_name(member)
        if dotted is None:
            return None
        head = dotted.split(".")[0]
        if self.scope.owner(head) is not None or self._names.starts_at_variable(dotted):
            return None
        return dotted

    def _member(self, member: m.Member, *, called: bool) -> Kinds:
        dotted = self._global_path(member)
        if dotted is not None:
            self._refer_along(member)
            return self._names.find(dotted).kinds
        return self._read(member, self.value(member.value), called=called)

    def _refer_along(self, member: m.Member) -> None:
        current: m.Expr = member
        while isinstance(current, m.Member):
            dotted = m.dotted_name(current)
            if dotted is not None and not current.store:
                self._facts.refer(current, "reads", self._names.find(dotted).constant)
            current = current.value
        if isinstance(current, m.Name):
            self._refer_to_global(current, current.id)

    def _read(self, member: m.Member, kinds: Kinds, *, called: bool) -> Kinds:
        held = holders(kinds)
        for holder in held:
            ref = holder.owner
            if ref is None:
                continue
            field = self._declarations.field(ref, member.attr)
            if field is not None:
                self._facts.refer(
                    member,
                    "writes" if member.store else "reads",
                    FieldRef(field.owner, member.attr),
                )
            if member.store:
                continue
            method = self._declarations.method(ref, member.attr)
            if method is None:
                continue
            if self._declarations.is_property(method):
                self._facts.refer(member, "calls", method)
                self._facts.record_getter(member, method)
            elif not called:
                self._facts.refer(member, "uses", method)
        return joined(self._declarations.member(holder, member.attr) for holder in held)

    def _await(self, expression: m.Await) -> Kinds:
        if isinstance(expression.value, m.Call):
            kinds = self._call(expression.value, awaited=True)
            self._facts.record(expression.value, kinds)
            return kinds
        self.value(expression.value)
        return ()

    def _call(self, call: m.Call, *, awaited: bool) -> Kinds:
        kinds = self._called(call, awaited=awaited)
        self.visit([*call.args, *call.keywords])
        return kinds

    def _called(self, call: m.Call, *, awaited: bool) -> Kinds:
        function = call.func
        if isinstance(function, m.Name) and self.scope.owner(function.id) is None:
            if function.id == self._profile.super_name and self._owner is not None:
                return self._inherited(self._owner)
            self._facts.record(function, self.value(function))
            return self._call_global(call, function.id, awaited=awaited)
        if isinstance(function, m.Member):
            return self._call_member(call, function, awaited=awaited)
        return self._call_value(call, self.value(function), awaited=awaited)

    def _call_global(self, call: m.Call, dotted: str, *, awaited: bool) -> Kinds:
        name = self._names.find(dotted)
        if name.resolved is not None:
            return self._run(call, name.resolved, awaited=awaited)
        if name.is_builtin:
            return _listed(self._profile.builtin_results.get(dotted))
        if name.resolved is None and self._names.starts_at_variable(dotted):
            return self._call_value(call, name.kinds, awaited=awaited)
        return ()

    def _call_member(self, call: m.Call, function: m.Member, *, awaited: bool) -> Kinds:
        dotted = self._global_path(function)
        if dotted is not None:
            self._facts.record(function, self._member(function, called=True))
            return self._call_global(call, dotted, awaited=awaited)
        receivers = self.value(function.value)
        self._facts.record(function, self._read(function, receivers, called=True))
        methods = [
            (method, receiver)
            for receiver in holders(receivers)
            if receiver.owner is not None
            for method in [self._declarations.method(receiver.owner, function.attr)]
            if method is not None
        ]
        if methods:
            return joined(
                [
                    self._run(call, method, awaited=awaited, receiver=receiver)
                    for method, receiver in methods
                ]
            )
        entries = entries_of(
            self._types,
            self._profile,
            receivers,
            function.attr,
            sure=len(call.args) != 1 or bool(call.keywords),
        )
        if entries:
            return entries
        if function.attr in self._profile.same_type_methods and receivers:
            return receivers
        return _listed(self._profile.method_results.get(function.attr))

    def _call_value(self, call: m.Call, called: Kinds, *, awaited: bool) -> Kinds:
        results: list[Kinds] = []
        for kind in called:
            made = kind.type.owner if kind.type.cat == "class" else None
            if made is not None:
                results.append(
                    self._run(call, made, awaited=awaited, receiver=kind.type)
                )
            elif kind.returns is not None:
                waiting = kind.is_async and not awaited
                results.append(self._awaitable() if waiting else kind.returns)
            elif kind.type.cat == "callable" and kind.type.args:
                results.append(known(unwrapped(kind.type.args[-1])))
        return joined(results)

    def _run(
        self,
        call: m.Call,
        target: Resolved,
        *,
        awaited: bool,
        receiver: PinType | None = None,
    ) -> Kinds:
        workspace = self._declarations.workspace
        if isinstance(target, SymbolRef) and workspace.parsed_class(target) is not None:
            self._facts.record_callee(call, target, bound=False)
            self._facts.refer(call, "creates", target)
            self._facts.refer(call, "creates", workspace.find_constructor(target))
            made = receiver.args[0] if receiver is not None and receiver.args else None
            return known(made or self._types.class_type(target))
        self._facts.record_callee(call, target, bound=receiver is not None)
        self._facts.refer(call, "calls", target)
        if not isinstance(target, SymbolRef):
            return ()
        function = workspace.parsed_function(target)
        if function is not None and function.node.is_async and not awaited:
            return self._awaitable()
        return self._declarations.returned(target, receiver)

    def _awaitable(self) -> Kinds:
        return (Kind(PinType(self._profile.awaitable_label, "any")),)

    def _inherited(self, owner: SymbolRef) -> Kinds:
        return joined(
            known(self._types.class_type(base))
            for base in self._declarations.bases(owner)
        )

    def _logical(self, expression: m.Logical) -> Kinds:
        values = [self.value(value) for value in expression.values]
        if all(main_type(value).cat == "bool" for value in values):
            return (Kind(BOOL),)
        return values[0]

    def _binary(self, expression: m.Binary) -> Kinds:
        left, right = self.value(expression.left), self.value(expression.right)
        categories = (main_type(left).cat, main_type(right).cat)
        if categories == ("int", "float"):
            return right
        if (
            categories[0] == "str"
            or categories == ("float", "int")
            or (categories[0] != "any" and categories[0] == categories[1])
        ):
            return left
        return ()

    def _unary(self, expression: m.Unary) -> Kinds:
        operand = self.value(expression.operand)
        return (Kind(BOOL),) if expression.op == "not" else operand

    def _compare(self, expression: m.Compare) -> Kinds:
        return self._made(expression, BOOL)

    def _conditional(self, expression: m.Conditional) -> Kinds:
        self.value(expression.test)
        return joined(
            (
                _present(self.value(branch))
                if _proves(expression.test, branch, held)
                else self.value(branch)
            )
            for branch, held in ((expression.body, True), (expression.orelse, False))
        )

    def _subscript(self, expression: m.Subscript) -> Kinds:
        held = self.value(expression.value)
        self.value(expression.index)
        whole = main_type(held)
        if whole.cat == "class" and whole.ref is not None:
            resolver = self._types.resolver(self._module)
            made = resolver.annotation(as_annotation(expression))
            return (Kind(class_of(self._profile, made)),)
        return item_of(self._types, held, expression.index)

    def _sequence(self, expression: m.Sequence) -> Kinds:
        label, category = self._profile.sequence_kinds.get(
            expression.kind, (expression.kind, "list")
        )
        self.visit(m.children(expression))
        elements = [
            None if isinstance(element, m.Spread) else self._facts.kinds_of(element)
            for element in expression.elements
        ]
        if expression.kind == "tuple" and all(elements):
            parts = tuple(main_type(kinds or ()) for kinds in elements)
            return (Kind(tuple_of(self._profile, parts), is_bare=True),)
        held = container(label, category, (_common(elements),))
        return (Kind(held, is_bare=True),)

    def _mapping(self, expression: m.Mapping) -> Kinds:
        self.visit(m.children(expression))
        keys = [self._facts.kinds_of(key) if key else None for key in expression.keys]
        values = [self._facts.kinds_of(value) for value in expression.values]
        held = container(*self._profile.mapping_kind, (_common(keys), _common(values)))
        return (Kind(held, is_bare=True),)

    def _interpolation(self, expression: m.Interpolation) -> Kinds:
        if expression.spec is not None:
            self.value(expression.spec)
        return self.value(expression.value)

    def _assign(self, expression: m.AssignExpr) -> Kinds:
        kinds = self.value(expression.value)
        self.bind(expression.target, kinds)
        return kinds

    def _augmented(self, expression: m.AugAssignExpr) -> Kinds:
        current = self.value(expression.target)
        value = self.value(expression.value)
        return current if isinstance(expression.target, m.Name) else value

    def _comprehension(self, expression: m.Comprehension) -> Kinds:
        outer = self.scope
        self.scope = Scope(expression.bound, outer)
        try:
            for clause in expression.clauses:
                items = self.value(clause.iterable)
                self.bind(clause.target, element_of(self._types, items))
                self._facts.record(clause, items)
                self.visit(clause.conditions)
            results = [self.value(part) for part in expression.results]
        finally:
            self.scope = outer
        shape = self._profile.comprehensions.get(expression.kind)
        if shape is None:
            return ()
        return (Kind(gathered(shape, [main_type(kinds) for kinds in results])),)


def gathered(shape: ComprehensionShape, elements: list[PinType]) -> PinType:
    if len(elements) != len(shape.results):
        return PinType(shape.label, shape.cat)
    return container(shape.label, shape.cat, tuple(elements))


def _proves(test: m.Expr, value: m.Expr, held: bool) -> bool:
    name = m.dotted_name(value)
    if name is None:
        return False
    if isinstance(test, m.Compare) and len(test.ops) == 1:
        against = test.comparators[0]
        is_none = isinstance(against, m.Literal) and against.value is None
        wanted = "is not" if held else "is"
        return is_none and test.ops[0] == wanted and m.dotted_name(test.left) == name
    return held and m.dotted_name(test) == name


def _present(kinds: Kinds) -> Kinds:
    return tuple(replace(kind, type=replace(kind.type, opt=False)) for kind in kinds)


def _common(held: Sequence[Kinds | None]) -> PinType:
    if not held or not all(held):
        return UNKNOWN
    found = list(dict.fromkeys(kind.type for kinds in held if kinds for kind in kinds))
    return union_of(found) if len(found) <= _MOST_HELD else UNKNOWN


def _listed(entry: tuple[str, str] | None) -> Kinds:
    return (Kind(PinType(*entry), is_bare=True),) if entry is not None else ()


def _on(
    kind: type[_Expression], handle: Callable[[Expressions, _Expression], Kinds]
) -> tuple[type[m.Expr], _Handler]:
    def run(expressions: Expressions, expression: m.Expr) -> Kinds:
        assert isinstance(expression, kind)
        return handle(expressions, expression)

    return kind, run


_HANDLERS: dict[type[m.Expr], _Handler] = dict(
    [
        _on(m.Name, Expressions._name),
        _on(m.Member, lambda own, e: own._member(e, called=False)),
        _on(m.Call, lambda own, e: own._call(e, awaited=False)),
        _on(m.Await, Expressions._await),
        _on(m.Literal, lambda own, e: known(literal_type(e.value))),
        _on(m.Logical, Expressions._logical),
        _on(m.Binary, Expressions._binary),
        _on(m.Unary, Expressions._unary),
        _on(m.Compare, Expressions._compare),
        _on(m.Conditional, Expressions._conditional),
        _on(m.Subscript, Expressions._subscript),
        _on(m.Template, lambda own, e: own._made(e, STR)),
        _on(m.Sequence, Expressions._sequence),
        _on(m.Mapping, Expressions._mapping),
        _on(m.Comprehension, Expressions._comprehension),
        _on(m.Function, lambda own, e: own._bodies.function(e)),
        _on(m.AssignExpr, Expressions._assign),
        _on(m.AugAssignExpr, Expressions._augmented),
        _on(m.Spread, lambda own, e: own.value(e.value)),
        _on(m.Interpolation, Expressions._interpolation),
    ]
)
