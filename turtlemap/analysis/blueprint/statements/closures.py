from collections.abc import Callable
from dataclasses import replace

from turtlemap.analysis import model as m
from turtlemap.analysis.blueprint.callees import FUNCTION_PIN
from turtlemap.analysis.blueprint.canvas import GraphNode
from turtlemap.analysis.blueprint.statements.bindings import Bindings
from turtlemap.analysis.blueprint.statements.context import BuildContext
from turtlemap.analysis.blueprint.values import CALLABLE, Signature, Value


class Closures:
    def __init__(
        self,
        context: BuildContext,
        bindings: Bindings,
        run: Callable[[BuildContext], None],
    ) -> None:
        self.context = context
        self.bindings = bindings
        self._run = run

    def define(self, statement: m.FunctionDef) -> None:
        self._build(statement.function, statement, bound_to=statement.function.name)

    def function_value(self, function: m.Function) -> Value:
        declaration = _declaration(function, self.context.profile.function_title)
        return self._build(declaration, function)

    def update(self, expression: m.AugAssignExpr, out_name: str) -> Value:
        return self.bindings.update(expression, out_name)

    def assign_name(self, name: str, value: Value, line: int) -> None:
        self.bindings.assign_name(name, value, line)

    def _build(
        self, function: m.FunctionDecl, source: m.Node, *, bound_to: str | None = None
    ) -> Value:
        graph = self.context.graph
        title = (
            self.context.profile.function_title if function.anonymous else function.name
        )
        frame = graph.add("closure", title, function.line)
        value = graph.output(frame, FUNCTION_PIN, CALLABLE)
        if bound_to is not None:
            self.context.scope.bind(bound_to, value)
        self._run(self.context.nested(function, frame))
        graph.signatures[frame.id] = self._signature(function)
        typed = self.context.facts.type_of(source)
        frame.outs[0].type = typed
        value = replace(value, type=typed)
        if bound_to is not None:
            self.context.scope.bind(bound_to, value)
        return value

    def _signature(self, function: m.FunctionDecl) -> Signature:
        parameters = tuple(
            parameter.name
            for parameter in function.params
            if parameter.kind in ("positional_only", "positional")
        )
        return Signature(parameters, function.is_async, function.anonymous)


def _declaration(function: m.Function, title: str) -> m.FunctionDecl:
    body = list(function.body)
    if function.expression is not None:
        body.append(
            m.Return(
                function.expression.line,
                function.expression.end_line,
                function.expression,
                origin=function.expression.origin,
            )
        )
    return m.FunctionDecl(
        function.line,
        function.end_line,
        function.name or title,
        function.params,
        None,
        body,
        is_async=function.is_async,
        anonymous=function.name is None,
        origin=function.origin,
    )
