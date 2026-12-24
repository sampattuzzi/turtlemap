from collections.abc import Iterable

from turtlemap.analysis import model as m

Variable = tuple[m.TypeExpr | None, m.Expr | None]


def module_variables(
    body: list[m.Stmt], definitions: Iterable[str]
) -> dict[str, Variable]:
    variables: dict[str, Variable] = {}
    pending: list[m.Stmt] = list(body)
    while pending:
        statement = pending.pop(0)
        if isinstance(statement, m.Assign):
            if (
                statement.annotation is not None
                and len(statement.targets) == 1
                and isinstance(statement.targets[0], m.Name)
            ):
                variables[statement.targets[0].id] = (
                    statement.annotation,
                    statement.value,
                )
                continue
            for target in statement.targets:
                for name in m.assigned_names(target) or []:
                    variables.setdefault(name.lstrip("*"), (None, statement.value))
        elif isinstance(statement, m.If):
            pending.extend([*statement.body, *statement.orelse])
        elif isinstance(statement, m.Try):
            pending.extend(
                [
                    *statement.body,
                    *statement.orelse,
                    *statement.finalbody,
                    *(item for handler in statement.handlers for item in handler.body),
                ]
            )
    for name in definitions:
        variables.pop(name, None)
    return variables


def names_declared_global(body: list[m.Stmt]) -> frozenset[str]:
    return frozenset(
        name
        for statement in body
        for node in m.walk(statement)
        if isinstance(node, m.Global)
        for name in node.names
    )
