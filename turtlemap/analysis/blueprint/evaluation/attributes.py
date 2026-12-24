from collections import Counter
from collections.abc import Callable, Sequence

from turtlemap.analysis import model as m
from turtlemap.analysis.blueprint.canvas import Graph, GraphNode
from turtlemap.analysis.blueprint.syntax import Form
from turtlemap.analysis.blueprint.scope import Scope
from turtlemap.analysis.blueprint.text import pin_name
from turtlemap.analysis.blueprint.values import Value
from turtlemap.analysis.resolution.facts import Facts
from turtlemap.analysis.types import PinType
from turtlemap.analysis.workspace.parsed import SymbolRef
from turtlemap.languages.language import Profile

_BaseKey = tuple[str | None, str | None, str | None, str | None]


class AttributeReads:
    def __init__(
        self,
        facts: Facts,
        profile: Profile,
        scope: Scope,
        graph: Graph,
        function: m.FunctionDecl,
        evaluate: Callable[[m.Expr], Value],
    ) -> None:
        self._facts = facts
        self._profile = profile
        self._scope = scope
        self._graph = graph
        self._evaluate = evaluate
        self._attribute_counts = _attribute_counts(function)
        self._breaks: dict[_BaseKey, GraphNode] = {}
        self._getters: dict[tuple[_BaseKey, str], Value] = {}
        self._fields: dict[tuple[_BaseKey, str], Value] = {}

    def read(self, expression: m.Member) -> Value:
        members, base = _split_attribute(expression)
        attributes = [member.attr for member in members]
        if (
            isinstance(base, m.Name)
            and not self._scope.is_local(base.id)
            and not self._facts.names.starts_at_variable(
                m.dotted_name(expression) or ""
            )
        ):
            return self._scope.global_value(
                f"{base.id}.{'.'.join(attributes)}", expression.line
            )
        current = self._evaluate(base)
        prefix = base.id if isinstance(base, m.Name) else None
        holder: m.Expr = base
        base_name = pin_name(base)
        index = 0
        while index < len(attributes):
            end = self._group_end(prefix, attributes, index)
            getter_at = self._first_getter(members, index, end)
            if getter_at is not None and getter_at[0] == index:
                current = self._getter_read(
                    current, base_name, members[index], getter_at[1]
                )
                holder = members[index]
                base_name = attributes[index]
                prefix = f"{prefix}.{base_name}" if prefix is not None else None
                index += 1
                continue
            if getter_at is not None:
                end = getter_at[0] - 1
            name = ".".join(attributes[index : end + 1])
            current = self._break_read(current, holder, base_name, name, members[end])
            holder = members[end]
            base_name = attributes[end]
            prefix = f"{prefix}.{name}" if prefix is not None else None
            index = end + 1
        return current

    def _group_end(
        self, prefix: str | None, attributes: Sequence[str], start: int
    ) -> int:
        if prefix is None:
            return len(attributes) - 1
        first = self._attribute_counts[".".join([prefix, *attributes[: start + 1]])]
        end = start
        while (
            end + 1 < len(attributes)
            and self._attribute_counts[".".join([prefix, *attributes[: end + 2]])]
            == first
        ):
            end += 1
        return end

    def _first_getter(
        self, members: Sequence[m.Member], start: int, end: int
    ) -> tuple[int, SymbolRef] | None:
        for position in range(start, end + 1):
            getter = self._facts.getter(members[position])
            if getter is not None:
                return position, getter
        return None

    def _getter_read(
        self, base: Value, base_name: str, member: m.Member, getter: SymbolRef
    ) -> Value:
        frame = self._graph.frame_of(base)
        attribute = member.attr
        key = (_base_key(base, frame), attribute)
        cached = self._getters.get(key)
        if cached is not None:
            return cached
        with self._graph.inside(frame):
            node = self._graph.add(
                "method", f"{base_name}.{attribute}", member.line, target=getter
            )
            node.form = Form("suffix", f".{attribute}")
            node.links = self._facts.links(member)
        self._graph.connect(node, self._profile.instance_receiver, base)
        value = self._graph.output(node, attribute, self._facts.type_of(member))
        self._getters[key] = value
        return value

    def _break_read(
        self,
        base: Value,
        holder: m.Expr,
        base_name: str,
        attribute: str,
        member: m.Member,
    ) -> Value:
        frame = self._graph.frame_of(base)
        key = _base_key(base, frame)
        node = self._breaks.get(key)
        if node is None:
            held = self._facts.type_of(holder)
            label = _type_name(held) or base_name
            with self._graph.inside(frame):
                node = self._graph.add(
                    "break", f"Break {label}", member.line, target=held.ref
                )
                node.form = Form("fields")
            self._graph.connect(node, base_name, base)
            self._breaks[key] = node
        read = self._fields.get((key, attribute))
        if read is None:
            read = self._graph.output(
                node,
                attribute,
                self._facts.type_of(member),
                links=self._facts.links(member),
            )
            self._fields[(key, attribute)] = read
        return read


def _base_key(base: Value, frame: str | None) -> _BaseKey:
    return (frame, base.node, base.pin, base.literal)


def _split_attribute(expression: m.Member) -> tuple[list[m.Member], m.Expr]:
    members: list[m.Member] = []
    current: m.Expr = expression
    while isinstance(current, m.Member):
        members.insert(0, current)
        current = current.value
    return members, current


def _attribute_counts(definition: m.FunctionDecl) -> Counter[str]:
    counts: Counter[str] = Counter()
    for node in m.walk(definition):
        if isinstance(node, m.Member):
            name = m.dotted_name(node)
            if name is not None:
                counts[name] += 1
    return counts


def _type_name(pin_type: PinType) -> str | None:
    if pin_type.ref is not None:
        return pin_type.ref.sym.rsplit(".", 1)[-1]
    if pin_type.cat == "any":
        return None
    if (
        pin_type.opt
        and pin_type.label.startswith("Optional[")
        and pin_type.label.endswith("]")
    ):
        return pin_type.label[len("Optional[") : -1]
    return pin_type.label
