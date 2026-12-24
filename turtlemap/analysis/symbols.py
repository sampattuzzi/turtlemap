from typing import Any

from turtlemap.analysis import model as m
from turtlemap.analysis.fields import (
    class_fields,
    value_text,
    value_type,
)
from turtlemap.analysis.import_summary import module_imports
from turtlemap.analysis.type_parameters import (
    FoundParameter,
    TypeParameters,
    bound_names,
)
from turtlemap.analysis.pin_type import (
    UNKNOWN,
    class_of,
    gathered_arguments,
    gathered_keywords,
    literal_type,
    union_of,
)
from turtlemap.analysis.types import Field, TypeResolver, TypeSystem
from turtlemap.analysis.workspace.parsed import (
    ExternalRef,
    ParsedClass,
    ParsedFunction,
    ParsedModule,
    SymbolRef,
)
from turtlemap.languages.language import Spelling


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
            resolver.annotation(node.returns)
            if node.returns is not None
            else literal_type(None) if node.is_constructor else UNKNOWN
        ).to_json(profile.spelling),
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
                    gathered_arguments(
                        profile, resolver.annotation(parameter.annotation)
                    ).to_json(profile.spelling),
                ]
            )
        else:
            out.append(
                [
                    f"{profile.mapping_spread_prefix}{parameter.name}",
                    gathered_keywords(
                        profile, resolver.annotation(parameter.annotation)
                    ).to_json(profile.spelling),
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
    summary.update(_field_lists(fields, is_enum, module.language.profile.spelling))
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


def _field_lists(
    fields: list[Field], is_enum: bool, spelling: Spelling
) -> dict[str, list[list[Any]]]:
    if is_enum:
        return {
            "members": [[field.name, field.value or ""] for field in fields],
            "fields": [],
        }
    return {"fields": [[field.name, field.type.to_json(spelling)] for field in fields]}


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
    return union_of(pins).to_json(resolver.module.language.profile.spelling)


def _annotations(node: m.FunctionDecl) -> list[m.TypeExpr]:
    found = [
        parameter.annotation
        for parameter in node.params
        if parameter.annotation is not None
    ]
    return [*found, node.returns] if node.returns is not None else found


def _constants(resolver: TypeResolver, module: ParsedModule) -> list[list[Any]]:
    out: list[list[Any]] = []
    for name, statement in module.constants.items():
        pin = (
            resolver.annotation(statement.annotation)
            if statement.annotation is not None
            else value_type(resolver, statement.value)
        )
        shown = pin.to_json(module.language.profile.spelling)
        out.append([name, shown, value_text(module, statement.value) or ""])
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
            else class_of(profile, owner)
        )
    else:
        pin = resolver.annotation(parameter.annotation)
    entry: list[Any] = [parameter.name, pin.to_json(profile.spelling)]
    if parameter.default is not None:
        entry.append(value_text(module, parameter.default) or "")
    return entry


def _first_paragraph(doc: str | None) -> str | None:
    if not doc:
        return None
    return doc.strip().split("\n\n")[0].replace("\n", " ")[:400]
