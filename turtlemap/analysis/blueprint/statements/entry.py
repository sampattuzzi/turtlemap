from turtlemap.analysis import model as m
from turtlemap.analysis.blueprint.canvas import (
    GraphNode,
)
from turtlemap.analysis.blueprint.syntax import Form
from turtlemap.analysis.blueprint.statements.context import BuildContext


class EntryNode:
    def __init__(self, context: BuildContext) -> None:
        self.context = context

    def node(self) -> GraphNode:
        function = self.context.function.node
        node = self.context.graph.add("entry", function.name, function.line)
        node.form = Form("entry", function.name)
        self._bind_receiver(node, function)
        self.bind_parameters(node)
        return node

    def bind_parameters(self, node: GraphNode) -> None:
        function = self.context.function.node
        profile = self.context.profile
        for parameter in function.params:
            if parameter.kind in ("positional_only", "positional"):
                self._bind_parameter(node, parameter, parameter.name)
        self._bind_spread(node, function, "variadic", profile.spread_prefix)
        for parameter in function.params:
            if parameter.kind == "keyword_only":
                self._bind_parameter(node, parameter, parameter.name)
        self._bind_spread(
            node, function, "variadic_keyword", profile.mapping_spread_prefix
        )

    def _bind_receiver(self, node: GraphNode, function: m.FunctionDecl) -> None:
        receiver = function.implicit_receiver
        if receiver is None or self.context.function.class_qualname is None:
            return
        self.context.scope.bind(
            receiver,
            self.context.graph.output(
                node, receiver, self.context.facts.type_of(function)
            ),
        )

    def _bind_spread(
        self, node: GraphNode, function: m.FunctionDecl, kind: str, prefix: str
    ) -> None:
        for parameter in function.params:
            if parameter.kind == kind:
                self._bind_parameter(node, parameter, f"{prefix}{parameter.name}")

    def _bind_parameter(
        self, node: GraphNode, parameter: m.Parameter, pin: str
    ) -> None:
        pin_type = self.context.facts.type_of(parameter)
        self.context.scope.bind(
            parameter.name, self.context.graph.output(node, pin, pin_type)
        )
