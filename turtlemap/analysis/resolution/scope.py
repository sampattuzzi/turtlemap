from collections.abc import Iterable, Sequence

from turtlemap.analysis.kinds import Kinds, joined

Environment = dict[str, Kinds]


class Scope:
    def __init__(self, names: Iterable[str], parent: "Scope | None" = None) -> None:
        self.names = set(names)
        self.parent = parent
        self.env: Environment = {}
        self.ever: Environment = {}
        self.declared: Environment = {}
        self.captured: Environment = {}
        self.unset: set[str] = set()

    def owner(self, name: str) -> "Scope | None":
        scope: Scope | None = self
        while scope is not None and name not in scope.names:
            scope = scope.parent
        return scope

    def value(self, name: str) -> Kinds | None:
        owner = self.owner(name)
        if owner is None:
            return None
        if name not in owner.env:
            owner.unset.add(name)
        kinds = owner.env.get(name, ()) or owner.declared.get(name, ())
        crossed: Scope | None = self
        while crossed is not None and crossed is not owner:
            crossed.captured[name] = joined((crossed.captured.get(name, ()), kinds))
            crossed = crossed.parent
        return kinds

    def bind(self, name: str, kinds: Kinds) -> None:
        owner = self.owner(name)
        if owner is None:
            return
        owner.env[name] = kinds
        owner.ever[name] = joined((owner.ever.get(name, ()), kinds))

    def declare(self, name: str, kinds: Kinds) -> None:
        owner = self.owner(name)
        if owner is not None:
            owner.declared[name] = kinds

    def learned_since(self, inner: "Scope") -> bool:
        return any(
            set(self.ever.get(name, ())) - set(seen)
            for name, seen in inner.captured.items()
            if name in self.names
        )


def merged(environments: Sequence[Environment]) -> Environment:
    first, *others = environments
    if not others:
        return first
    result = dict(first)
    for other in others:
        for name, kinds in other.items():
            earlier = result.get(name)
            if earlier is None:
                result[name] = kinds
            elif earlier is not kinds and earlier != kinds:
                result[name] = joined((earlier, kinds))
    return result
