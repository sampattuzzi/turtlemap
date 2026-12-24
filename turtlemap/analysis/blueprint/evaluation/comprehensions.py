from collections.abc import Callable
from dataclasses import dataclass, replace

from turtlemap.analysis import model as m
from turtlemap.analysis.blueprint.canvas import Flow, GraphNode
from turtlemap.analysis.blueprint.code_shapes import flat_targets, target_label
from turtlemap.analysis.blueprint.scope import Scope
from turtlemap.analysis.blueprint.syntax import Form
from turtlemap.analysis.blueprint.text import LABEL_LIMIT, shorten
from turtlemap.analysis.blueprint.values import BOOL, Value
from turtlemap.analysis.pin_type import PinType
from turtlemap.analysis.resolution.expressions import gathered
from turtlemap.analysis.resolution.resolved import ResolvedFunction
from turtlemap.languages.language import ComprehensionShape, Profile

KEEP_IF = "keep if"
YIELD_FROM = "yield from"
RESULTS_TITLE = "Results"
START = "start"


@dataclass(frozen=True)
class _Clause:
    frame: GraphNode
    result: Value
    elements: list[PinType]


class Comprehensions:
    def __init__(
        self,
        facts: ResolvedFunction,
        profile: Profile,
        scope: Scope,
        flow: Flow,
        evaluate: Callable[[m.Expr], Value],
        text: Callable[[m.Node], str],
    ) -> None:
        self._facts = facts
        self._profile = profile
        self._scope = scope
        self._flow = flow
        self._graph = flow.graph
        self._evaluate = evaluate
        self._text = text

    def value(self, expression: m.Comprehension) -> Value:
        shape = self._profile.comprehensions[expression.kind]
        with self._scope.local_bindings(expression.bound):
            outer = self._clause(expression, 0, shape)
        outer.frame.badge = shape.badge
        return outer.result

    def _clause(
        self, expression: m.Comprehension, index: int, shape: ComprehensionShape
    ) -> _Clause:
        clause = expression.clauses[index]
        produces = shape if index == 0 else self._profile.comprehensions["generator"]
        items = self._evaluate(clause.iterable)
        frame = self._frame(clause, items)
        result = self._graph.output(frame, "", PinType(produces.label, produces.cat))
        self._bind_targets(frame, clause)
        outside = self._flow.tails
        self._flow.resume([(frame, START)])
        with self._graph.inside(frame.id):
            conditions = [self._evaluate(test) for test in clause.conditions]
            if index == len(expression.clauses) - 1:
                values = [self._evaluate(part) for part in expression.results]
                pins = list(zip(shape.results, values))
                elements = [self._facts.type_of(part) for part in expression.results]
            else:
                inner = self._clause(expression, index + 1, shape)
                pins = [(YIELD_FROM, inner.result)]
                elements = inner.elements
            self._band(clause.line, pins, conditions)
        self._flow.resume(outside)
        if frame.exec_outs and START in frame.exec_outs:
            self._flow.step(frame)
        typed = gathered(produces, elements)
        frame.outs[0].type = typed
        return _Clause(frame, replace(result, type=typed), elements)

    def _frame(self, clause: m.ComprehensionClause, items: Value) -> GraphNode:
        names = ", ".join(self._label(target) for target in flat_targets(clause.target))
        source = shorten(self._text(clause.iterable), LABEL_LIMIT)
        frame = self._graph.add(
            "comprehension",
            f"{names} in {source}",
            clause.line,
            note="async for" if clause.is_async else None,
        )
        self._graph.connect(frame, "items", items)
        return frame

    def _bind_targets(self, frame: GraphNode, clause: m.ComprehensionClause) -> None:
        for target in flat_targets(clause.target):
            output = self._graph.output(
                frame, self._label(target), self._facts.type_of(target)
            )
            name = _bound_name(target)
            if name is not None:
                self._scope.bind(name, output)

    def _band(
        self, line: int, pins: list[tuple[str, Value]], conditions: list[Value]
    ) -> None:
        band = self._graph.add("collect", RESULTS_TITLE, line)
        band.form = Form("labelled")
        for name, value in pins:
            self._graph.connect(band, name, value)
        for condition in conditions:
            self._graph.connect(band, KEEP_IF, condition, BOOL)

    def _label(self, target: m.Expr) -> str:
        return target_label(target, self._profile.spread_prefix, self._text)


def _bound_name(target: m.Expr) -> str | None:
    if isinstance(target, m.Name):
        return target.id
    if isinstance(target, m.Spread):
        return _bound_name(target.value)
    return None
