from collections.abc import Callable
from pathlib import Path
from textwrap import dedent
from typing import Any

import pytest

from turtlemap.analysis import model as m
from turtlemap.analysis.blueprint.builder import build_function_graph
from turtlemap.analysis.project import Project
from turtlemap.analysis.resolution.expressions import Expressions
from turtlemap.analysis.resolution.facts import Facts, Reference
from turtlemap.analysis.resolution.resolved import resolved
from turtlemap.analysis.resolution.resolver import resolve_function
from turtlemap.analysis.resolution.targets import target_id

HOMES = """
    from dataclasses import dataclass


    @dataclass
    class Room:
        name: str
        area: float

        def heat(self) -> int:
            return 1


    @dataclass
    class House:
        name: str
        rooms: list[Room]

        def heat(self) -> int:
            return 2
"""


def test_a_value_set_in_a_branch_is_read_with_the_type_it_has_there(
    tmp_path: Path,
) -> None:
    links = make_links(
        tmp_path,
        """
        def warm(thing: Room, swap: bool, house: House) -> str:
            first = thing.name
            if swap:
                thing = house
                return thing.name
            return first
        """,
    )

    assert {"f:main.py:Room.name", "f:main.py:House.name"} <= links


def test_a_variable_read_after_a_branch_can_be_either_type(tmp_path: Path) -> None:
    links = make_links(
        tmp_path,
        """
        def warm(room: Room, house: House, whole: bool) -> int:
            thing = room
            if whole:
                thing = house
            return thing.heat()
        """,
    )

    assert {"m:main.py:Room.heat", "m:main.py:House.heat"} <= links


def test_a_call_after_a_branch_shows_every_method_it_can_run(tmp_path: Path) -> None:
    graph = make_graph(
        tmp_path,
        """
        def warm(room: Room, house: House, whole: bool) -> int:
            thing = room
            if whole:
                thing = house
            return thing.heat()
        """,
    )

    call = the_node(graph, "thing.heat")
    held = call["ins"][0]["type"]
    assert set(call["links"]) == {
        "m:main.py:Room.heat",
        "m:main.py:House.heat",
    }
    assert {ref["sym"] for ref in (held["ref"], *held["also"])} == {"Room", "House"}


def test_reading_and_setting_a_property_link_to_it(tmp_path: Path) -> None:
    graph = make_graph(
        tmp_path,
        """
        def warm(room: Room) -> None:
            room.area = len(room.name)
        """,
    )

    assert the_node(graph, "Set room.area")["links"] == ["f:main.py:Room.area"]
    assert the_node(graph, "Break Room")["outs"][0]["links"] == ["f:main.py:Room.name"]


def test_making_an_object_links_to_its_class(tmp_path: Path) -> None:
    graph = make_graph(
        tmp_path,
        """
        def warm() -> Room:
            return Room("hall", 2.0)
        """,
    )

    assert the_node(graph, "Make Room")["links"] == ["cls:main.py:Room"]


def test_an_inner_async_call_that_is_not_awaited_gives_a_coroutine(
    tmp_path: Path,
) -> None:
    graph = make_graph(
        tmp_path,
        """
        async def warm(room: Room) -> None:
            async def find() -> Room:
                return room
            waiting = find()
            found = await find()
        """,
    )

    labels = [
        node["outs"][0]["type"]["label"]
        for node in graph["nodes"]
        if node["title"] == "find" and node["kind"] == "call"
    ]
    assert labels == ["Coroutine", "Room"]


def test_a_class_method_inherited_from_a_library_gives_the_class(
    tmp_path: Path,
) -> None:
    links = make_links(
        tmp_path,
        """
        from pydantic import BaseModel


        class Plan(BaseModel):
            size: int


        def warm(text: str) -> int:
            return Plan.model_validate(text).size
        """,
    )

    assert "f:main.py:Plan.size" in links


def test_a_name_kept_from_inside_a_comprehension_has_its_type(tmp_path: Path) -> None:
    links = make_links(
        tmp_path,
        """
        def find(name: str) -> Room | None: ...


        def warm(names: list[str]) -> list[float]:
            return [found.area for name in names if (found := find(name)) is not None]
        """,
    )

    assert "f:main.py:Room.area" in links


def test_one_statement_that_cannot_be_resolved_does_not_lose_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Expressions, "value", make_failing_on("broken"))
    facts, project = make_facts(
        tmp_path,
        """
        def warm(room: Room, broken: int) -> float:
            kept = room.name
            print(broken)
            return room.area
        """,
    )

    assert len(facts.skipped) == 1
    assert {"f:main.py:Room.name", "f:main.py:Room.area"} <= ids(project, facts)


def test_every_link_a_blueprint_shows_is_one_the_map_has(tmp_path: Path) -> None:
    source = """
        LIMIT = 3


        def warm(house: House, extra: Room) -> list[int]:
            extra.area = LIMIT
            return [room.heat() for room in house.rooms if room.area > LIMIT]
    """
    graph = make_graph(tmp_path, source)
    facts, project = make_facts(tmp_path, source)

    assert shown_links(graph) <= ids(project, facts)
    assert {
        "c:main.py:LIMIT",
        "f:main.py:House.rooms",
        "f:main.py:Room.area",
        "m:main.py:Room.heat",
    } <= shown_links(graph)


@pytest.mark.parametrize("empty", ["[]", "list()"])
def test_an_annotated_list_emptied_later_still_holds_what_it_was_declared_to(
    tmp_path: Path, empty: str
) -> None:
    graph = make_graph(
        tmp_path,
        f"""
        def warm(kept: list[Room] | None) -> int:
            kept = {empty}
            for one in kept:
                one.heat()
            return 0
        """,
    )

    assert the_node(graph, "one.heat")["links"] == ["m:main.py:Room.heat"]


def test_setting_something_in_a_library_draws_no_node_for_the_library(
    tmp_path: Path,
) -> None:
    graph = make_graph(
        tmp_path,
        """
        import providers


        def warm(rules: str) -> None:
            providers.mail.Yahoo.rules = rules
        """,
    )

    assert [node["title"] for node in graph["nodes"]] == [
        "warm",
        "Set providers.mail.Yahoo.rules",
    ]


def make_project(tmp_path: Path, source: str) -> Project:
    (tmp_path / "main.py").write_text(dedent(HOMES) + dedent(source))
    return Project(tmp_path)


def make_facts(tmp_path: Path, source: str) -> tuple[Facts, Project]:
    project = make_project(tmp_path, source)
    module = project.workspace.module("main.py")
    assert module is not None
    function = module.functions["warm"]
    return resolve_function(project.declarations, module, function), project


def make_links(tmp_path: Path, source: str) -> set[str]:
    facts, project = make_facts(tmp_path, source)
    return ids(project, facts)


def make_graph(tmp_path: Path, source: str) -> dict[str, Any]:
    facts, project = make_facts(tmp_path, source)
    module = project.workspace.module("main.py")
    assert module is not None
    return build_function_graph(resolved(facts), module, module.functions["warm"])


def make_failing_on(name: str) -> Callable[[Expressions, m.Expr], Any]:
    real = Expressions.value

    def value(expressions: Expressions, expression: m.Expr) -> Any:
        if isinstance(expression, m.Name) and expression.id == name:
            raise ValueError(name)
        return real(expressions, expression)

    return value


def ids(project: Project, facts: Facts) -> set[str]:
    return {
        link
        for link in (id_of(project, reference) for reference in facts.references)
        if link is not None
    }


def id_of(project: Project, reference: Reference) -> str | None:
    return target_id(project.workspace, reference.target)


def shown_links(graph: dict[str, Any]) -> set[str]:
    holders = [
        holder
        for node in graph["nodes"]
        for holder in (node, *node["ins"], *node["outs"])
    ]
    return {link for holder in holders for link in holder.get("links", [])}


def the_node(graph: dict[str, Any], title: str) -> dict[str, Any]:
    matches: list[dict[str, Any]] = [
        node for node in graph["nodes"] if node["title"] == title
    ]
    assert len(matches) == 1, [node["title"] for node in graph["nodes"]]
    return matches[0]
