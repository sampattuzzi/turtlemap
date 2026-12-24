from collections.abc import Mapping
from dataclasses import dataclass, field

from turtlemap.analysis import model as m
from turtlemap.analysis.kinds import main_type
from turtlemap.analysis.resolution.declarations import Declarations
from turtlemap.analysis.pin_type import PinType
from turtlemap.analysis.workspace.parsed import ParsedModule, SymbolRef


@dataclass(frozen=True)
class CallShape:
    is_class: bool = False
    runs: SymbolRef | None = None
    parameters: tuple[str, ...] = ()
    vararg: str | None = None
    parameter_types: Mapping[str, PinType] = field(default_factory=dict)
    is_async: bool = False


def shape_of(declarations: Declarations, ref: SymbolRef, *, bound: bool) -> CallShape:
    workspace = declarations.workspace
    if workspace.parsed_class(ref) is not None:
        return _class_shape(declarations, ref)
    function = workspace.parsed_function(ref)
    module = workspace.module(ref.path)
    if function is None or module is None:
        return CallShape()
    node = function.node
    is_method = function.class_qualname is not None and node.binding != "static"
    return _function_shape(
        declarations,
        node,
        module,
        skip_first=is_method and (bound or node.binding == "class"),
    )


def _class_shape(declarations: Declarations, ref: SymbolRef) -> CallShape:
    workspace = declarations.workspace
    initializer = workspace.find_constructor(ref)
    if initializer is not None:
        function = workspace.parsed_function(initializer)
        module = workspace.module(initializer.path)
        if function is not None and module is not None:
            shape = _function_shape(
                declarations, function.node, module, skip_first=True
            )
            return CallShape(
                True,
                initializer,
                shape.parameters,
                shape.vararg,
                shape.parameter_types,
            )
    fields = _constructor_fields(declarations, ref)
    return CallShape(True, parameters=tuple(fields), parameter_types=fields)


def _function_shape(
    declarations: Declarations,
    node: m.FunctionDecl,
    module: ParsedModule,
    *,
    skip_first: bool,
) -> CallShape:
    positional = [
        parameter.name
        for parameter in node.params
        if parameter.kind in ("positional_only", "positional")
    ]
    if skip_first and node.implicit_receiver is None:
        positional = positional[1:]
    return CallShape(
        parameters=tuple(positional),
        vararg=next((p.name for p in node.params if p.kind == "variadic"), None),
        parameter_types={
            parameter.name: main_type(
                declarations.annotated(parameter.annotation, module)
            )
            for parameter in node.params
            if parameter.annotation is not None
        },
        is_async=node.is_async,
    )


def _constructor_fields(
    declarations: Declarations, ref: SymbolRef
) -> dict[str, PinType]:
    workspace = declarations.workspace
    fields: dict[str, PinType] = {}
    for ancestor in reversed(workspace.class_ancestry(ref)):
        parsed = workspace.parsed_class(ancestor)
        module = workspace.module(ancestor.path)
        if parsed is None or module is None:
            continue
        for statement in parsed.node.body:
            if (
                isinstance(statement, m.Assign)
                and statement.annotation is not None
                and isinstance(statement.targets[0], m.Name)
                and not _is_class_variable(module, statement.annotation)
            ):
                fields[statement.targets[0].id] = main_type(
                    declarations.annotated(statement.annotation, module)
                )
    return fields


def _is_class_variable(module: ParsedModule, annotation: m.TypeExpr) -> bool:
    return (
        isinstance(annotation, m.TypeName)
        and annotation.dotted.rsplit(".", 1)[-1]
        in module.language.profile.types.class_variable
    )
