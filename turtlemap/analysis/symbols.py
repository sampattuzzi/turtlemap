from typing import Any

from turtlemap.analysis import model as m
from turtlemap.analysis.fields import (
    class_fields,
    module_constants,
    value_text,
    value_type,
)
from turtlemap.analysis.import_summary import module_imports
from turtlemap.analysis.type_parameters import (
    FoundParameter,
    TypeParameters,
    bound_names,
)
from turtlemap.analysis.types import (
    Field,
    PinType,
    TypeResolver,
    TypeSystem,
    UNKNOWN,
)
from turtlemap.analysis.workspace.parsed import (
    ExternalRef,
    ParsedClass,
    ParsedFunction,
    ParsedModule,
    SymbolRef,
)


def module_summary(types: TypeSystem, module: ParsedModule) -> dict[str, Any]:
    resolver = types.resolver(module)
    generics = TypeParameters(types.workspace)
    symbols: list[dict[str, Any]] = []
    for name, qualname in module.top_level.items():
        if qualname in module.classes:
            symbols.extend(
                _class_summaries(
                    types, resolver, module, module.classes[qualname], generics
                )
            )
        elif qualname in module.functions:
            symbols.append(
                function_summary(resolver, module, module.functions[qualname], generics)
            )
    symbols.sort(key=lambda s: int(s["line"]))
    summary: dict[str, Any] = {
        "path": module.path,
        "name": module.name,
        "doc": _first_paragraph(module.code.doc),
        "symbols": symbols,
        "constants": _constants(resolver, module),
        "typeVars": [
            [found.parameter.name, found.line, _bound_type(types, found)]
            for found in generics.declared(module).values()
        ],
        "imports": module_imports(types, module),
        "lines": len(module.lines),
    }
    if module.language.name != "python":
        summary["lang"] = module.language.name
    return summary


def function_summary(
    resolver: TypeResolver,
    module: ParsedModule,
    function: ParsedFunction,
    generics: TypeParameters | None = None,
    inherited: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    node = function.node
    profile = module.language.profile
    summary: dict[str, Any] = {
        "kind": "function",
        "name": node.name,
        "qual": function.qualname,
        "line": node.line,
        "end": node.end_line or node.line,
        "complexity": m.decision_points(node) + 1,
        "params": parameters(resolver, module, function),
        "returns": (
            resolver.annotation(node.returns).to_json()
            if node.returns is not None
            else (
                PinType(profile.none_text, "none").to_json()
                if node.is_constructor
                else UNKNOWN.to_json()
            )
        ),
    }
    if node.is_async:
        summary["async"] = True
    doc = _first_paragraph(node.doc)
    if doc:
        summary["doc"] = doc
    decorators = [module.language.text(d) for d in node.decorators]
    if decorators:
        summary["decorators"] = decorators
    if node.anonymous:
        summary["anonymous"] = True
    own = [
        found.parameter.name
        for found in (generics or TypeParameters(resolver.system.workspace)).mentioned(
            module, _annotations(node)
        )
        if found.parameter.name not in inherited
    ]
    if own:
        summary["typeParams"] = own
    return summary


def parameters(
    resolver: TypeResolver, module: ParsedModule, function: ParsedFunction
) -> list[list[Any]]:
    profile = module.language.profile
    out: list[list[Any]] = []
    index = 0
    for parameter in function.node.params:
        if parameter.kind in ("positional_only", "positional"):
            out.append(_param(resolver, module, function, parameter, index))
            index += 1
        elif parameter.kind == "keyword_only":
            out.append(_param(resolver, module, function, parameter, -1))
        elif parameter.kind == "variadic":
            out.append(
                [
                    f"{profile.spread_prefix}{parameter.name}",
                    PinType(
                        profile.variadic_label.format(_label(resolver, parameter)),
                        "list",
                    ).to_json(),
                ]
            )
        else:
            out.append(
                [
                    f"{profile.mapping_spread_prefix}{parameter.name}",
                    PinType(
                        profile.keywords_label.format(_label(resolver, parameter)),
                        "map",
                    ).to_json(),
                ]
            )
    return out


def _class_summaries(
    types: TypeSystem,
    resolver: TypeResolver,
    module: ParsedModule,
    parsed: ParsedClass,
    generics: TypeParameters,
) -> list[dict[str, Any]]:
    parameters = generics.mentioned(module, parsed.node.bases)
    inherited = frozenset(found.parameter.name for found in parameters)
    ref = SymbolRef(module.path, parsed.qualname)
    category = types.class_category(ref)
    is_enum = category == "enum"
    bases, external_bases = _bases(types, ref)
    fields = class_fields(types, ref)
    summary: dict[str, Any] = {
        "kind": "enum" if is_enum else "class",
        "name": parsed.qualname,
        "qual": parsed.qualname,
        "cat": category,
        "line": parsed.node.line,
        "end": parsed.node.end_line or parsed.node.line,
        "bases": bases,
        "methods": [
            function_summary(resolver, module, module.functions[q], generics, inherited)
            for q in parsed.methods.values()
            if q in module.functions
        ],
    }
    stereo = types.stereotype(ref)
    if stereo:
        summary["stereo"] = stereo
    if external_bases:
        summary["extBases"] = external_bases
    if parameters:
        summary["typeParams"] = [
            [found.parameter.name, _bound_type(types, found)] for found in parameters
        ]
    summary.update(_field_lists(fields, is_enum))
    doc = _first_paragraph(parsed.node.doc)
    if doc:
        summary["doc"] = doc
    out = [summary]
    for child in _nested_classes(module, parsed):
        out.extend(_class_summaries(types, resolver, module, child, generics))
    return out


def _bases(types: TypeSystem, ref: SymbolRef) -> tuple[list[dict[str, str]], list[str]]:
    bases: list[dict[str, str]] = []
    external_bases: list[str] = []
    for _, base in types.workspace.base_classes(ref):
        if (
            isinstance(base, SymbolRef)
            and types.workspace.parsed_class(base) is not None
        ):
            bases.append(base.to_json())
        elif isinstance(base, ExternalRef):
            external_bases.append(
                f"{base.module}.{base.name}" if base.name else base.module
            )
    return bases, external_bases


def _field_lists(fields: list[Field], is_enum: bool) -> dict[str, list[list[Any]]]:
    if is_enum:
        return {
            "members": [[field.name, field.value or ""] for field in fields],
            "fields": [],
        }
    return {"fields": [[field.name, field.type.to_json()] for field in fields]}


def _nested_classes(module: ParsedModule, parsed: ParsedClass) -> list[ParsedClass]:
    depth = parsed.qualname.count(".") + 1
    return [
        child
        for q, child in module.classes.items()
        if q.startswith(parsed.qualname + ".") and q.count(".") == depth
    ]


def _bound_type(types: TypeSystem, found: FoundParameter) -> dict[str, Any] | None:
    names = bound_names(found.parameter)
    if not names:
        return None
    resolver = types.resolver(found.module)
    pins = [resolver.named(name) for name in names]
    if len(pins) == 1:
        return pins[0].to_json()
    return PinType(" | ".join(pin.label for pin in pins), "any").to_json()


def _annotations(node: m.FunctionDecl) -> list[m.TypeExpr]:
    found = [
        parameter.annotation
        for parameter in node.params
        if parameter.annotation is not None
    ]
    return [*found, node.returns] if node.returns is not None else found


def _constants(resolver: TypeResolver, module: ParsedModule) -> list[list[Any]]:
    out: list[list[Any]] = []
    for name, statement in module_constants(module):
        pin = (
            resolver.annotation(statement.annotation)
            if statement.annotation is not None
            else value_type(resolver, statement.value)
        )
        out.append([name, pin.to_json(), value_text(module, statement.value) or ""])
    return out


def _param(
    resolver: TypeResolver,
    module: ParsedModule,
    function: ParsedFunction,
    parameter: m.Parameter,
    index: int,
) -> list[Any]:
    profile = module.language.profile
    if (
        index == 0
        and function.class_qualname
        and parameter.annotation is None
        and parameter.name in profile.receiver_names
    ):
        owner = resolver.system.class_type(
            SymbolRef(module.path, function.class_qualname)
        )
        pin = (
            owner
            if parameter.name == profile.instance_receiver
            else PinType(f"type[{owner.label}]", "class", ref=owner.ref)
        )
    else:
        pin = resolver.annotation(parameter.annotation)
    entry: list[Any] = [parameter.name, pin.to_json()]
    if parameter.default is not None:
        entry.append(value_text(module, parameter.default) or "")
    return entry


def _label(resolver: TypeResolver, parameter: m.Parameter) -> str:
    return (
        resolver.annotation(parameter.annotation).label
        if parameter.annotation is not None
        else "Any"
    )


def _first_paragraph(doc: str | None) -> str | None:
    if not doc:
        return None
    return doc.strip().split("\n\n")[0].replace("\n", " ")[:400]
