from dataclasses import dataclass

from turtlemap.analysis.resolution.declarations import ConstantRef
from turtlemap.analysis.type_parameters import FoundParameter
from turtlemap.analysis.workspace.parsed import ExternalRef, Resolved, SymbolRef
from turtlemap.analysis.workspace.workspace import Workspace


@dataclass(frozen=True)
class FieldRef:
    owner: SymbolRef
    name: str


Target = Resolved | FieldRef | ConstantRef | FoundParameter


def target_id(workspace: Workspace, target: Target | None) -> str | None:
    if isinstance(target, FieldRef):
        return f"f:{target.owner.path}:{target.owner.sym}.{target.name}"
    if isinstance(target, ConstantRef):
        return f"c:{target.path}:{target.name}"
    if isinstance(target, FoundParameter):
        return target.id
    if isinstance(target, ExternalRef):
        return (
            f"libn:{target.module}.{target.name}"
            if target.name
            else f"libmod:{target.module}"
        )
    if not isinstance(target, SymbolRef):
        return None
    if workspace.parsed_class(target) is not None:
        return f"cls:{target.path}:{target.sym}"
    function = workspace.parsed_function(target)
    if function is None:
        return None
    return f"{'m' if function.class_qualname else 'fn'}:{target.path}:{target.sym}"
