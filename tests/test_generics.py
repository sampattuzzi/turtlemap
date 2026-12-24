from pathlib import Path
from textwrap import dedent
from typing import Any

import pytest

from turtlemap.analysis.blueprint.builder import build_function_graph
from turtlemap.analysis.project import Project
from turtlemap.analysis.resolution.resolved import resolved
from turtlemap.analysis.resolution.resolver import resolve_function

HOMES = """
    from collections.abc import Awaitable, Callable, Mapping
    from typing import Annotated, Generic, Literal, NewType, TypeVar

    RoomId = NewType("RoomId", str)
    T = TypeVar("T")
    K = TypeVar("K")
    V = TypeVar("V")


    class Room:
        area: float


    class Plan:
        cost: float


    class Store(Generic[T]):
        latest: T

        def load(self, key: str) -> T: ...

        def load_or(self, key: str) -> T | Plan: ...

        def everything(self) -> dict[str, T]: ...


    class PlanStore(Store[Plan]):
        pass


    class FrozenDict(Mapping[K, V]):
        pass


    class Rooms(FrozenDict[RoomId, Room]):
        pass
"""


@pytest.mark.parametrize(
    ("annotation", "linked"),
    [
        ("dict[RoomId, tuple[Room, 'Plan']]", ["c:RoomId", "cls:Room", "cls:Plan"]),
        ("FrozenDict[RoomId, Room]", ["cls:FrozenDict", "c:RoomId", "cls:Room"]),
        ("Callable[[Room], Plan]", ["cls:Room", "cls:Plan"]),
        ("Room | Plan", ["cls:Room", "cls:Plan"]),
        ("list[T]", ["tv:T"]),
        ("Store[Plan]", ["cls:Store", "cls:Plan"]),
        ("list[type[Room]]", ["cls:Room"]),
        ("Literal['Room']", []),
    ],
)
def test_every_name_in_a_type_points_at_what_it_names(
    tmp_path: Path, annotation: str, linked: list[str]
) -> None:
    thing = type_of_parameter(tmp_path, annotation)

    links = [part[1] for part in thing.get("parts", []) if isinstance(part, list)]
    assert [link.replace(":main.py", "") for link in links] == linked


@pytest.mark.parametrize(
    ("annotation", "shown"),
    [
        ("dict[str, list[Room | None]]", "dict[str, list[Optional[Room]]]"),
        ("Callable[..., Awaitable[Room]]", "Callable[..., Awaitable[Room]]"),
        ("list[Annotated[int, 'metres']]", "list[int]"),
        ("Room | Plan | None", "Optional[Room | Plan]"),
        ("tuple[Room, ...]", "tuple[Room, ...]"),
        ("Literal['warm', 3]", "Literal[warm, 3]"),
    ],
)
def test_a_type_is_written_out_from_its_structure(
    tmp_path: Path, annotation: str, shown: str
) -> None:
    assert type_of_parameter(tmp_path, annotation)["label"] == shown


@pytest.mark.parametrize(
    ("annotation", "body"),
    [
        ("dict[RoomId, list[Room]]", "thing[key][0]"),
        ("dict[RoomId, tuple[Plan, Room]]", "thing[key][1]"),
        ("dict[RoomId, Room]", "[one for one in thing.values()][0]"),
        ("dict[RoomId, Room]", "[one for _, one in thing.items()][0]"),
        ("dict[RoomId, Room]", "thing.get(key)"),
        ("list[tuple[Plan, Room]]", "[one for _, one in thing][0]"),
        ("Rooms", "thing[key]"),
        ("Rooms", "[one for _, one in thing.items()][0]"),
        ("Callable[[str], Room]", "thing(key)"),
        ("Callable[[str], list[Room]]", "thing(key)[0]"),
        ("Room", "[thing][0]"),
        ("Room", "{key: thing}[key]"),
        ("Room", "{key: thing for _ in key}[key]"),
        ("Plan | Room", "thing"),
        ("Store[Room]", "thing.load(key)"),
        ("Store[Room]", "thing.latest"),
        ("Store[Room]", "thing.everything()[key]"),
        ("Store[list[Room]]", "thing.load(key)[0]"),
    ],
)
def test_taking_something_out_of_a_generic_gives_its_argument(
    tmp_path: Path, annotation: str, body: str
) -> None:
    assert "f:main.py:Room.area" in links_after(
        tmp_path, annotation, f"return ({body}).area"
    )


@pytest.mark.parametrize("taken", ["thing.load(key)", "thing.latest"])
def test_a_class_filling_in_a_generic_base_gives_the_filled_in_type(
    tmp_path: Path, taken: str
) -> None:
    assert "f:main.py:Plan.cost" in links_after(
        tmp_path, "PlanStore", f"return {taken}.cost"
    )


def test_an_argument_already_in_a_choice_is_not_listed_twice(tmp_path: Path) -> None:
    graph = graph_after(tmp_path, "Store[Plan]", "return thing.load_or(key)")

    call = next(node for node in graph["nodes"] if node["title"] == "thing.load_or")
    assert call["outs"][0]["type"]["label"] == "Plan"


@pytest.mark.parametrize(
    "choice",
    [
        "thing if thing is not None else Room()",
        "Room() if thing is None else thing",
        "thing if thing else Room()",
    ],
)
def test_a_value_checked_to_be_there_is_not_optional(
    tmp_path: Path, choice: str
) -> None:
    graph = graph_after(tmp_path, "Room | None", f"return {choice}")

    chosen = next(node for node in graph["nodes"] if node["title"] == "Select")
    assert chosen["outs"][0]["type"]["label"] == "Room"


def test_unpacking_gives_each_name_its_own_type(tmp_path: Path) -> None:
    links = links_after(
        tmp_path,
        "tuple[Plan, str, Room]",
        "plan, *_, room = thing\n    return plan.cost + room.area",
    )

    assert {"f:main.py:Plan.cost", "f:main.py:Room.area"} <= links


def test_making_a_generic_class_keeps_the_arguments_it_was_made_with(
    tmp_path: Path,
) -> None:
    links = links_after(tmp_path, "str", "return Store[Room]().latest.area")

    assert "f:main.py:Room.area" in links


def test_a_field_belongs_with_every_class_in_its_type(tmp_path: Path) -> None:
    source = HOMES + """

    class House:
        plans: dict[RoomId, tuple[Room, Plan]]
"""
    (tmp_path / "main.py").write_text(dedent(source))
    edges = Project(tmp_path).overview()["edges"]

    held = {
        edges["ids"][target]
        for origin, target, kinds, *_ in edges["rows"]
        if edges["ids"][origin] == "f:main.py:House.plans" and "has" in kinds
    }
    assert held == {"cls:main.py:Room", "cls:main.py:Plan"}


def test_typescript_types_keep_their_structure(tmp_path: Path) -> None:
    (tmp_path / "main.ts").write_text(dedent("""
        class Room { area: number = 0 }
        class Plan { cost: number = 0 }

        export function warm(
          rooms: Map<string, Room[]>,
          pair: [Plan, Room],
          pick: (plan: Plan) => Room | undefined,
          several: (Room | Plan)[],
        ): number {
          return rooms.get("a")[0].area + pair[1].area;
        }
    """))
    graph = draw(tmp_path, "main.ts")

    entry = next(node for node in graph["nodes"] if node["kind"] == "entry")
    shown = {pin["name"]: pin["type"]["label"] for pin in entry["outs"]}
    assert shown == {
        "rooms": "Map<string, Room[]>",
        "pair": "[Plan, Room]",
        "pick": "(plan: Plan) ⇒ Room | undefined",
        "several": "(Room | Plan)[]",
    }
    assert "f:main.ts:Room.area" in pin_links(graph)


def type_of_parameter(tmp_path: Path, annotation: str) -> dict[str, Any]:
    graph = graph_after(tmp_path, annotation, "print(thing)")
    entry = next(node for node in graph["nodes"] if node["kind"] == "entry")
    found: dict[str, Any] = entry["outs"][0]["type"]
    return found


def links_after(tmp_path: Path, annotation: str, body: str) -> set[str]:
    return pin_links(graph_after(tmp_path, annotation, body))


def graph_after(tmp_path: Path, annotation: str, body: str) -> dict[str, Any]:
    source = f"\n\ndef warm(thing: {annotation}, key: str):\n    {body}\n"
    (tmp_path / "main.py").write_text(dedent(HOMES) + source)
    return draw(tmp_path, "main.py")


def draw(tmp_path: Path, path: str) -> dict[str, Any]:
    project = Project(tmp_path)
    module = project.workspace.module(path)
    assert module is not None
    function = module.functions["warm"]
    facts = resolve_function(project.declarations, module, function)
    assert facts.skipped == []
    return build_function_graph(resolved(facts), module, function)


def pin_links(graph: dict[str, Any]) -> set[str]:
    return {
        link
        for node in graph["nodes"]
        for pin in node["outs"]
        for link in pin.get("links", [])
    }
