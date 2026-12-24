from turtlemap.analysis import model as m
from turtlemap.analysis.resolution.resolved import ResolvedFunction
from turtlemap.analysis.workspace.parsed import (
    ParsedFunction,
    ParsedModule,
)
from turtlemap.languages.language import Language, Profile
from turtlemap.analysis.blueprint.canvas import (
    Flow,
    MAX_NODES,
    Graph,
    GraphNode,
)
from turtlemap.analysis.blueprint.variables import find_variables
from turtlemap.analysis.blueprint.callees import Callees
from turtlemap.analysis.blueprint.evaluation.expressions import Expressions
from turtlemap.analysis.blueprint.scope import Scope


class BuildContext:
    def __init__(
        self,
        facts: ResolvedFunction,
        module: ParsedModule,
        function: ParsedFunction,
        *,
        parent: "BuildContext | None" = None,
        frame: GraphNode | None = None,
    ) -> None:
        self.facts = facts
        self.module = module
        self.language: Language = module.language
        self.profile: Profile = module.language.profile
        self.function = function
        self.frame = frame
        self.graph: Graph = parent.graph if parent is not None else Graph(MAX_NODES)
        self.variables = find_variables(
            function.node, module.language.profile.receiver_names
        )
        self.graph.changed_in_place |= self.variables.changed_in_place
        self.scope: Scope = Scope(
            facts,
            self.graph,
            m.bound_names(function.node),
            parent=parent.scope if parent is not None else None,
            frame=frame.id if frame is not None else None,
            variables=self.variables.names,
        )
        self.flow = Flow(self.graph)
        self.expressions = Expressions(
            facts,
            module,
            Callees(facts, module),
            self.scope,
            self.flow,
            function.node,
        )
        self.calls = self.expressions.calls
        self.return_type = (
            facts.type_of(function.node.returns)
            if function.node.returns is not None
            else None
        )

    def nested(self, function: m.FunctionDecl, frame: GraphNode) -> "BuildContext":
        return BuildContext(
            self.facts,
            self.module,
            ParsedFunction(
                f"{self.function.qualname}.{function.name}",
                function,
                self.function.class_qualname,
            ),
            parent=self,
            frame=frame,
        )

    def text(self, node: m.Node) -> str:
        return self.language.text(node)
