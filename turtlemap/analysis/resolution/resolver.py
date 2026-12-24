from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import TypeVar

from turtlemap.analysis import model as m
from turtlemap.analysis.kinds import Kind, Kinds, element_of, joined, known, main_type
from turtlemap.analysis.resolution.declarations import Declarations
from turtlemap.analysis.resolution.expressions import Expressions
from turtlemap.analysis.resolution.facts import Facts
from turtlemap.analysis.resolution.names import CALLABLE, GlobalNames
from turtlemap.analysis.resolution.scope import Environment, Scope, merged
from turtlemap.analysis.types import PinType, native
from turtlemap.analysis.workspace.parsed import ParsedFunction, ParsedModule, SymbolRef

_MOST_LOOP_PASSES = 3

_Statement = TypeVar("_Statement", bound=m.Stmt)
_Handler = Callable[[m.Stmt], None]


def resolve_function(
    declarations: Declarations, module: ParsedModule, function: ParsedFunction
) -> Facts:
    owner = (
        SymbolRef(module.path, function.class_qualname)
        if function.class_qualname is not None
        else None
    )
    resolver = _Resolver(declarations, module, owner)
    resolver.method(function.node)
    return resolver.facts


def resolve_value(
    declarations: Declarations, module: ParsedModule, value: m.Expr
) -> Facts:
    resolver = _Resolver(declarations, module, None)
    resolver.expressions.value(value)
    return resolver.facts


class _Resolver:
    def __init__(
        self, declarations: Declarations, module: ParsedModule, owner: SymbolRef | None
    ) -> None:
        self.facts = Facts(GlobalNames(declarations, module))
        self.expressions = Expressions(
            declarations, module, owner, self.facts, Scope(()), self
        )
        self._declarations = declarations
        self._module = module
        self._profile = module.language.profile
        self._owner = owner
        self._reachable = True
        self._breaks: list[Environment] = []
        self._continues: list[Environment] = []
        self._returned: list[Kinds] = []
        self._inner: list[tuple[Callable[[], object], Scope]] = []
        self._handlers = self._statement_handlers()

    @property
    def scope(self) -> Scope:
        return self.expressions.scope

    def method(self, function: m.FunctionDecl) -> None:
        self.expressions.scope = Scope(_own_names(function))
        self._bind_receiver(function)
        self._bind_parameters(function)
        self._bind_unannotated_receiver(function)
        if function.returns is not None:
            self._annotated(function.returns)
        self._body(function.body)

    def function(self, function: m.Function) -> Kinds:
        body = list(function.body)
        label = function.name or self._profile.function_title
        declaration = m.FunctionDecl(
            function.line,
            function.end_line,
            label,
            function.params,
            None,
            body,
            is_async=function.is_async,
        )
        return self._closure(declaration, function.expression)

    def statement(self, statement: m.Stmt) -> None:
        handler = self._handlers.get(type(statement))
        try:
            if handler is not None:
                handler(statement)
            else:
                self.expressions.visit(m.children(statement))
        except RecursionError:
            raise
        except Exception as error:
            self.facts.skipped.append((statement, error))

    def _statement_handlers(self) -> dict[type[m.Stmt], _Handler]:
        return dict(
            [
                _on(m.Assign, self._assign),
                _on(m.AugAssign, self._augmented_assign),
                _on(m.Return, self._return),
                _on(m.Raise, self._raise),
                _on(m.If, self._if),
                _on(m.For, self._for),
                _on(m.While, self._while),
                _on(m.With, self._with),
                _on(m.Try, self._try),
                _on(m.Match, self._match),
                _on(m.Delete, self._delete),
                _on(m.Break, lambda s: self._leave(self._breaks)),
                _on(m.Continue, lambda s: self._leave(self._continues)),
                _on(m.FunctionDef, self._define_function),
                _on(m.ClassDef, self._define_class),
                _on(m.Import, lambda s: None),
            ]
        )

    def _block(self, statements: Sequence[m.Stmt]) -> None:
        for statement in statements:
            self.statement(statement)

    def _body(self, statements: Sequence[m.Stmt]) -> None:
        outer = self._inner
        self._inner = []
        self._reachable = True
        self._block(statements)
        scope = self.scope
        late = [run for run, inner in self._inner if scope.learned_since(inner)]
        if late:
            scope.env = dict(scope.ever)
            for run in late:
                run()
        self._inner = outer

    def _bind_receiver(self, function: m.FunctionDecl) -> None:
        if function.implicit_receiver is not None and self._owner is not None:
            self.scope.names.add(function.implicit_receiver)
            own = self._own_kinds(function)
            self.scope.bind(function.implicit_receiver, own)
            self.facts.record(function, own)

    def _bind_unannotated_receiver(self, function: m.FunctionDecl) -> None:
        positional = [
            parameter
            for parameter in function.params
            if parameter.kind in ("positional_only", "positional")
        ]
        if (
            self._owner is None
            or function.implicit_receiver is not None
            or function.binding == "static"
            or not positional
        ):
            return
        first = positional[0]
        annotated = self.facts.kinds_of(first)
        if first.annotation is not None and (
            first.name not in self._profile.receiver_names
            or main_type(annotated).ref is not None
        ):
            return
        kinds = self._own_kinds(function)
        self.scope.bind(first.name, kinds)
        self.scope.declare(first.name, kinds)
        self.facts.record(first, kinds)

    def _own_kinds(self, function: m.FunctionDecl) -> Kinds:
        assert self._owner is not None
        own = self._declarations.types.class_type(self._owner)
        if function.binding == "class":
            own = replace(own, cat="class", label=f"type[{own.label}]")
        return (Kind(own),)

    def _bind_parameters(self, function: m.FunctionDecl) -> None:
        for parameter in function.params:
            kinds = self._declarations.annotated(parameter.annotation, self._module)
            if parameter.kind == "variadic":
                label = self._profile.variadic_label
                if label != "{}" or not kinds:
                    kinds = (_gathering(label, "list", kinds),)
            elif parameter.kind == "variadic_keyword":
                label = self._profile.keywords_label
                kinds = (_gathering(label, "map", kinds),)
            self.scope.bind(parameter.name, kinds)
            self.scope.declare(parameter.name, kinds)
            self.facts.record(parameter, kinds)

    def _define_function(self, statement: m.FunctionDef) -> None:
        function = statement.function
        self.expressions.visit(function.decorators)
        if function.anonymous:
            self.scope.names.add(function.name)
        self.scope.bind(function.name, (Kind(CALLABLE),))
        kinds = self._closure(function, None)
        self.scope.bind(function.name, kinds)
        self.facts.record(statement, kinds)

    def _define_class(self, statement: m.ClassDef) -> None:
        declaration = statement.cls
        self.scope.bind(declaration.name, (Kind(CALLABLE),))
        self.expressions.visit([*declaration.bases, *declaration.decorators])
        outer = self.scope
        self.expressions.scope = Scope((), outer)
        self._block(declaration.body)
        self.expressions.scope = outer

    def _closure(self, function: m.FunctionDecl, expression: m.Expr | None) -> Kinds:
        for parameter in function.params:
            self.expressions.visit(m.children(parameter))
        if function.returns is not None:
            self.expressions.visit([function.returns])
            self._annotated(function.returns)
        outer = self.scope
        inner = Scope(_own_names(function), outer)

        def run() -> Kinds:
            return self._run_closure(function, expression, inner)

        self._inner.append((run, inner))
        return run()

    def _run_closure(
        self, function: m.FunctionDecl, expression: m.Expr | None, inner: Scope
    ) -> Kinds:
        saved = (
            self.scope,
            self._reachable,
            self._breaks,
            self._continues,
            self._returned,
        )
        self.expressions.scope = inner
        self._breaks, self._continues, self._returned = [], [], []
        self._bind_parameters(function)
        self._body(function.body)
        if expression is not None:
            self._returned.append(self.expressions.value(expression))
        returned = self._returned
        (
            self.expressions.scope,
            self._reachable,
            self._breaks,
            self._continues,
            self._returned,
        ) = saved
        return (self._closure_kind(function, returned),)

    def _closure_kind(self, function: m.FunctionDecl, returned: list[Kinds]) -> Kind:
        if function.returns is not None:
            result = self._declarations.annotated(function.returns, self._module)
        elif returned:
            result = joined(returned)
        else:
            result = (Kind(PinType(self._profile.no_result_label, "none")),)
        shown = native(main_type(result), self._profile.literal_labels).label
        prefix = "async " if function.is_async else ""
        if function.is_async:
            shown = self._profile.awaitable_label
        parameters = ", ".join(
            parameter.name
            for parameter in function.params
            if parameter.kind in ("positional_only", "positional")
        )
        return Kind(
            PinType(f"{prefix}({parameters}) ⇒ {shown}", "callable"),
            returns=result,
            is_async=function.is_async,
        )

    def _assign(self, statement: m.Assign) -> None:
        value = (
            self.expressions.value(statement.value)
            if statement.value is not None
            else ()
        )
        if statement.annotation is not None:
            self.expressions.visit([statement.annotation])
            value = self._annotated(statement.annotation)
            for target in statement.targets:
                if isinstance(target, m.Name):
                    self.scope.declare(target.id, value)
        for target in statement.targets:
            self.expressions.bind(target, value)

    def _annotated(self, annotation: m.TypeExpr) -> Kinds:
        kinds = self._declarations.annotated(annotation, self._module)
        self.facts.record(annotation, kinds)
        return kinds

    def _augmented_assign(self, statement: m.AugAssign) -> None:
        self.expressions.value(statement.target)
        self.expressions.value(statement.value)

    def _return(self, statement: m.Return) -> None:
        if statement.value is not None:
            self._returned.append(self.expressions.value(statement.value))
        self._reachable = False

    def _raise(self, statement: m.Raise) -> None:
        self.expressions.visit(m.children(statement))
        self._reachable = False

    def _leave(self, exits: list[Environment]) -> None:
        exits.append(dict(self.scope.env))
        self._reachable = False

    def _delete(self, statement: m.Delete) -> None:
        self.expressions.visit(statement.targets)

    def _if(self, statement: m.If) -> None:
        self.expressions.value(statement.test)
        self._branches(
            [
                lambda: self._block(statement.body),
                lambda: self._block(statement.orelse),
            ]
        )

    def _match(self, statement: m.Match) -> None:
        self.expressions.value(statement.subject)

        def run(case: m.Case) -> None:
            self.expressions.visit(m.children(case.pattern))
            for name in case.pattern.captures:
                self.scope.bind(name, ())
            if case.guard is not None:
                self.expressions.value(case.guard)
            self._block(case.body)

        exhaustive = any(
            case.pattern.catch_all and case.guard is None for case in statement.cases
        )
        arms = [lambda case=case: run(case) for case in statement.cases]
        self._branches(arms if exhaustive else [*arms, lambda: None])

    def _branches(self, arms: Sequence[Callable[[], None]]) -> None:
        start, entered = self.scope.env, self._reachable
        ends: list[Environment] = []
        for arm in arms:
            self.scope.env = dict(start)
            self._reachable = entered
            arm()
            if self._reachable:
                ends.append(self.scope.env)
        self.scope.env = merged(ends) if ends else start
        self._reachable = bool(ends)

    def _for(self, statement: m.For) -> None:
        items = self.expressions.value(statement.iter)
        element = element_of(self._declarations.types, items)

        def once() -> None:
            self.expressions.bind(statement.target, element)
            self._block(statement.body)

        self._loop(once, statement.orelse)

    def _while(self, statement: m.While) -> None:
        def once() -> None:
            self.expressions.value(statement.test)
            self._block(statement.body)

        self._loop(once, statement.orelse)

    def _loop(self, once: Callable[[], None], orelse: Sequence[m.Stmt]) -> None:
        entered = self._reachable
        outer = (self._breaks, self._continues, self.scope.unset)
        start = self.scope.env
        breaks: list[Environment] = []
        for _ in range(_MOST_LOOP_PASSES):
            self._breaks, self._continues, self.scope.unset = [], [], set()
            self.scope.env = dict(start)
            self._reachable = entered
            once()
            breaks = self._breaks
            ends = [self.scope.env] if self._reachable else []
            again = merged([start, *self._continues, *ends])
            settled = all(
                kinds == start.get(name)
                for name, kinds in again.items()
                if name in start or name in self.scope.unset
            )
            start = again
            if settled:
                break
        unset = self.scope.unset
        self._breaks, self._continues, self.scope.unset = outer
        self.scope.unset |= unset
        self.scope.env = dict(start)
        self._reachable = entered
        self._block(orelse)
        ends = [self.scope.env] if self._reachable else []
        if ends or breaks:
            self.scope.env = merged([*ends, *breaks])
        self._reachable = bool(ends or breaks)

    def _with(self, statement: m.With) -> None:
        for item in statement.items:
            context = self.expressions.value(item.context)
            if item.target is not None:
                self.expressions.bind(item.target, context)
        self._block(statement.body)

    def _try(self, statement: m.Try) -> None:
        start = dict(self.scope.env)
        entered = self._reachable
        self._block(statement.body)
        interrupted = merged([start, self.scope.env])
        self._block(statement.orelse)
        ends = [self.scope.env] if self._reachable else []
        for handler in statement.handlers:
            self.scope.env = dict(interrupted)
            self._reachable = entered
            if handler.type is not None:
                self.expressions.value(handler.type)
            if handler.name:
                caught = self._caught(handler)
                self.scope.bind(handler.name, caught)
                self.facts.record(handler, caught)
            self._block(handler.body)
            if self._reachable:
                ends.append(self.scope.env)
        self.scope.env = merged(ends) if ends else dict(interrupted)
        self._reachable = entered
        self._block(statement.finalbody)
        self._reachable = self._reachable and bool(ends)

    def _caught(self, handler: m.Handler) -> Kinds:
        dotted = m.dotted_name(handler.type) if handler.type is not None else None
        if dotted is None:
            return (Kind(PinType(self._profile.default_exception, "object")),)
        types = self._declarations.types
        return known(types.resolver(self._module).named(dotted))


def _own_names(function: m.FunctionDecl) -> frozenset[str]:
    return m.bound_names(function) - _declared_elsewhere(function.body)


def _declared_elsewhere(body: Sequence[m.Stmt]) -> frozenset[str]:
    found: set[str] = set()
    pending: list[m.Node] = list(body)
    while pending:
        node = pending.pop()
        if isinstance(node, m.Global):
            found.update(node.names)
        elif not isinstance(node, (m.FunctionDef, m.ClassDef, m.Expr, m.TypeExpr)):
            pending.extend(m.children(node))
    return frozenset(found)


def _gathering(label: str, category: str, each: Kinds) -> Kind:
    pin = main_type(each)
    return Kind(PinType(label.format(pin.label), category, items=pin.ref))


def _on(
    kind: type[_Statement], handle: Callable[[_Statement], None]
) -> tuple[type[m.Stmt], _Handler]:
    def run(statement: m.Stmt) -> None:
        assert isinstance(statement, kind)
        handle(statement)

    return kind, run
