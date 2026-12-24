import re
import time
from dataclasses import dataclass
from pathlib import Path
from textwrap import dedent
from typing import Iterator

import pytest
from playwright.sync_api import Browser, Locator, Page, expect, sync_playwright

from turtlemap.projects.host import ProjectHost
from turtlemap.projects.seen import SeenStore
from turtlemap.review.comments import CommentStore
from turtlemap.web.server import start_server

TOKEN = "ui-token"

SHOP = {
    "shop/__init__.py": "",
    "shop/pricing.py": '''
        """Prices for the shop.

        Kept in one place."""
        RATES = {
            "plain": 1,
            "gold": 2,
        }


        class Price:
            def total(self, count: int) -> int:
                return count * RATES["plain"]


        def cheapest(prices: list[Price]) -> Price:
            return min(prices, key=lambda price: price.total(1))
    ''',
    "shop/orders.py": """
        from shop.pricing import Price, cheapest


        class Order:
            def __init__(self, price: Price) -> None:
                self.price = price

            def cost(self) -> int:
                return self.price.total(2)


        def best(prices: list[Price]) -> Price:
            choice = cheapest(prices)
            return choice
    """,
    "shop/report.py": """
        from shop.orders import Order


        def summary(order: Order) -> str:
            return str(order.cost())
    """,
    "shop/desk.py": """
        from shop.orders import Order
        from shop.pricing import Price


        def take_order(price: Price) -> Order:
            return Order(price)


        def quote(chosen: Price) -> int:
            order = take_order(chosen)
            return order.cost()
    """,
    "shop/offers.py": """
        from abc import ABC, abstractmethod


        class Offer(ABC):
            @abstractmethod
            def apply(self, total: int) -> int: ...


        class Discount(Offer):
            def apply(self, total: int) -> int:
                return total - 1


        class DoubleDiscount(Discount):
            def apply(self, total: int) -> int:
                return super().apply(total) - 1


        def charge(offer: Offer, amount: int) -> int:
            return offer.apply(amount)
    """,
    "shop/shelves.py": """
        from typing import NewType

        from shop.pricing import Price

        ShelfId = NewType("ShelfId", str)


        def dearest(priced_items_by_shelf: dict[ShelfId, list[Price]]) -> int:
            return len(priced_items_by_shelf)
    """,
    "notes/text.py": """
        def shout(words: str) -> str:
            return words.upper()
    """,
    "shop/stock/levels.py": """
        def low(count: int) -> bool:
            return count < 3
    """,
    "shop/stock/bins/racks.py": """
        def rack(name: str) -> str:
            return name.title()
    """,
    "shop/tills/drawers/coins.py": """
        def count(coins: list[int]) -> int:
            return sum(coins)
    """,
}

PRICING = "mod:shop/pricing.py"
ORDERS = "mod:shop/orders.py"
REPORT = "mod:shop/report.py"
DESK = "mod:shop/desk.py"
SHELVES = "mod:shop/shelves.py"
OFFERS = "mod:shop/offers.py"
DISCOUNT = "cls:shop/offers.py:Discount"
DOUBLE_DISCOUNT = "cls:shop/offers.py:DoubleDiscount"
NOTES = "mod:notes/text.py"
PRICE = "cls:shop/pricing.py:Price"
ORDER = "cls:shop/orders.py:Order"
SHOP_FOLDER = "pkg:shop"
STOCK = "pkg:shop/stock"
LEVELS = "mod:shop/stock/levels.py"
RACKS = "mod:shop/stock/bins/racks.py"
TILLS = "pkg:shop/tills"
COINS = "mod:shop/tills/drawers/coins.py"


@dataclass
class Site:
    address: str


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Site]:
    home = tmp_path_factory.mktemp("ui")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("XDG_CONFIG_HOME", str(home / "config"))
        patch.setenv("XDG_CACHE_HOME", str(home / "cache"))
        project = make_files(home / "project", SHOP)
        host = ProjectHost(cache_dir=home / "host-cache")
        server = start_server(
            host,
            TOKEN,
            seen_store=SeenStore(home / "seen"),
            comment_store=CommentStore(home / "comments"),
        )
        host.open(project)
        deadline = time.monotonic() + 20
        while not host.status()["ready"]:
            assert time.monotonic() < deadline
            time.sleep(0.05)
        yield Site(f"http://127.0.0.1:{server.server_address[1]}/?t={TOKEN}")
        server.shutdown()


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        launched = playwright.chromium.launch()
        yield launched
        launched.close()


@pytest.fixture
def page(site: Site, browser: Browser) -> Iterator[Page]:
    context = browser.new_context(viewport={"width": 1500, "height": 950})
    opened = context.new_page()
    errors: list[str] = []
    opened.on("pageerror", lambda error: errors.append(str(error)))
    opened.goto(site.address)
    opened.wait_for_selector(".package-scene")
    yield opened
    context.close()
    assert errors == []


def test_watching_a_module_in_the_files_tree_shows_only_its_links_in_the_tree_and_on_the_map(
    page: Page,
) -> None:
    tree_row(page, PRICING).locator(".eye").click()

    expect_shown(page, [PRICING, ORDERS], hidden=[REPORT, NOTES])
    expect(map_box(page, PRICING).locator(".eye.on")).to_have_count(1)


def test_turning_the_eye_off_on_the_map_shows_everything_in_the_tree_again(
    page: Page,
) -> None:
    tree_row(page, PRICING).locator(".eye").click()
    map_box(page, PRICING).locator(".eye").click()

    expect_shown(page, [PRICING, ORDERS, REPORT, NOTES], hidden=[])
    expect(tree_row(page, PRICING).locator(".eye.on")).to_have_count(0)


def test_expanding_a_module_in_the_files_tree_opens_it_on_the_map(page: Page) -> None:
    tree_row(page, ORDERS).locator(".chev").click()

    expect(page.locator(f'#app .pd-folder[data-id="{ORDERS}"]')).to_have_count(1)
    expect(map_box(page, "cls:shop/orders.py:Order")).to_have_count(1)
    expect(tree_row(page, "cls:shop/orders.py:Order")).to_have_count(1)


def test_expanding_a_module_on_the_map_lists_its_symbols_in_the_files_tree(
    page: Page,
) -> None:
    map_box(page, PRICING).locator("button.chev").click()

    for symbol in [
        "cls:shop/pricing.py:Price",
        "fn:shop/pricing.py:cheapest",
        "c:shop/pricing.py:RATES",
    ]:
        expect(tree_row(page, symbol)).to_have_count(1)


def test_expanding_a_class_in_the_files_tree_shows_its_methods_on_both(
    page: Page,
) -> None:
    tree_row(page, ORDERS).locator(".chev").click()
    tree_row(page, "cls:shop/orders.py:Order").locator(".chev").click()

    expect(tree_row(page, "m:shop/orders.py:Order.cost")).to_have_count(1)
    expect(map_box(page, "m:shop/orders.py:Order.cost")).to_have_count(1)


def test_expanding_a_module_leaves_its_classes_collapsed(page: Page) -> None:
    tree_row(page, ORDERS).locator(".chev").click()

    expect_collapsed(page, ORDER)


def test_expanding_a_module_again_collapses_the_classes_opened_inside_it_before(
    page: Page,
) -> None:
    tree_row(page, ORDERS).locator(".chev").click()
    tree_row(page, ORDER).locator(".chev").click()
    tree_row(page, ORDERS).locator(".chev").click()
    map_box(page, ORDERS).locator("button.chev").click()

    expect_collapsed(page, ORDER)


def test_opening_a_folder_on_the_map_leaves_its_subfolders_folded(
    page: Page,
) -> None:
    folder_heading(page, SHOP_FOLDER).click()
    map_box(page, SHOP_FOLDER).click()

    expect_folded(page, STOCK)
    expect_shown(page, [ORDERS], hidden=[LEVELS, RACKS])


def test_opening_a_folder_in_the_files_tree_leaves_its_subfolders_folded(
    page: Page,
) -> None:
    tree_row(page, SHOP_FOLDER).locator(".chev").click()
    tree_row(page, SHOP_FOLDER).locator(".chev").click()

    expect_folded(page, STOCK)
    expect_shown(page, [ORDERS], hidden=[LEVELS, RACKS])


def test_opening_a_subfolder_shows_only_what_is_directly_inside_it(
    page: Page,
) -> None:
    tree_row(page, SHOP_FOLDER).locator(".chev").click()
    tree_row(page, SHOP_FOLDER).locator(".chev").click()
    tree_row(page, STOCK).locator(".chev").click()

    expect_folded(page, "pkg:shop/stock/bins")
    expect_shown(page, [LEVELS], hidden=[RACKS])


def test_finding_a_file_in_a_folded_folder_leaves_the_folders_beside_it_folded(
    page: Page,
) -> None:
    tree_row(page, SHOP_FOLDER).locator(".chev").click()
    find(page, "racks.py")

    expect_shown(page, [RACKS, LEVELS], hidden=[COINS])
    expect_folded(page, TILLS)


def test_clicking_a_box_on_the_map_marks_it_in_the_files_tree(page: Page) -> None:
    map_box(page, ORDERS).locator("button.chev").click()
    map_box(page, "cls:shop/orders.py:Order").click()

    expect(page.locator(".tree-row.active")).to_have_attribute(
        "data-id", "cls:shop/orders.py:Order"
    )


def test_clicking_a_file_in_the_tree_marks_its_box_on_the_map(page: Page) -> None:
    tree_row(page, REPORT).locator(".tree-item").click()

    expect(map_box(page, REPORT)).to_have_class(make_class_pattern("pinned"))


def test_hovering_a_link_in_the_dependency_pane_lights_its_ribbon_on_the_map(
    page: Page,
) -> None:
    map_box(page, ORDERS).click()
    pane_link(page, PRICING).hover()

    expect(page.locator(".pd-ribbon.hot")).to_have_count(1)
    expect(page.locator(".pd-ribbon.hot")).to_have_attribute(
        "data-link", f"{ORDERS}|{PRICING}"
    )


def test_clicking_a_link_in_the_dependency_pane_selects_that_connection(
    page: Page,
) -> None:
    map_box(page, ORDERS).click()
    pane_link(page, PRICING).locator(".link-file-name").click()

    expect_connection_in_pane(page, "orders.py", "pricing.py", "cheapest()")
    expect(page.locator(".pd-ribbon.hot")).to_have_attribute(
        "data-link", f"{ORDERS}|{PRICING}"
    )


def test_clicking_a_ribbon_selects_the_same_connection(page: Page) -> None:
    point_at_ribbon(page, f"{ORDERS}|{PRICING}")
    page.mouse.down()
    page.mouse.up()
    page.mouse.move(5, 500)

    expect_connection_in_pane(page, "orders.py", "pricing.py", "cheapest()")


def test_hovering_a_ribbon_shows_its_dependencies_in_the_pane_not_a_card(
    page: Page,
) -> None:
    point_at_ribbon(page, f"{REPORT}|{ORDERS}")

    expect_connection_in_pane(page, "report.py", "orders.py", "Order.cost()")
    expect(page.locator(".edge-card")).to_have_count(0)

    page.mouse.move(5, 500)

    expect(page.locator(".explain .link-title")).to_have_count(0)


def test_clicking_a_function_on_the_map_opens_its_blueprint(page: Page) -> None:
    map_box(page, PRICING).locator("button.chev").click()
    map_box(page, "fn:shop/pricing.py:cheapest").click()

    expect_blueprint_of(page, "cheapest")


def test_clicking_a_function_in_the_files_tree_opens_its_blueprint(page: Page) -> None:
    tree_row(page, PRICING).locator(".chev").click()
    tree_row(page, "fn:shop/pricing.py:cheapest").locator(".tree-item").click()

    expect_blueprint_of(page, "cheapest")


def test_clicking_a_folded_constant_in_the_code_pane_unfolds_and_folds_it(
    page: Page,
) -> None:
    map_box(page, PRICING).click()
    constant = page.locator('.code-view [data-lines="shop/pricing.py:4"]')

    constant.click()
    expect(page.locator(".code-view")).to_contain_text('"gold": 2,')

    constant.click()
    expect(page.locator(".code-view")).not_to_contain_text('"gold": 2,')


def test_clicking_a_folded_docstring_in_the_code_pane_unfolds_it(page: Page) -> None:
    map_box(page, PRICING).click()
    page.locator('.code-view [data-lines="shop/pricing.py:1"]').click()

    expect(page.locator(".code-view")).to_contain_text("Kept in one place.")


def test_selecting_a_blueprint_node_lists_its_inputs_and_outputs(page: Page) -> None:
    make_blueprint(page, ORDERS, "fn:shop/orders.py:best")
    blueprint_node(page, "cheapest").click()

    expect(page.locator(".explain")).to_contain_text("Inputs")
    expect(page.locator(".explain .pin-list").first).to_contain_text("prices")
    expect(page.locator(".explain")).to_contain_text("Outputs")


def test_clicking_an_input_in_the_pane_selects_its_wire(page: Page) -> None:
    make_picked_wire(page)

    expect(page.locator(".scene .wire.picked")).to_have_count(1)
    expect(page.locator(".explain .kind").first).to_have_text("Wire")
    expect(page.locator(".explain .wire-ends .link-end")).to_have_count(2)


def test_clicking_the_start_of_a_wire_selects_the_node_it_comes_from(
    page: Page,
) -> None:
    make_picked_wire(page)
    page.locator(".explain .wire-ends .link-end").first.click()

    expect(page.locator(".scene .node.selected")).to_have_class(
        make_class_pattern("k-entry")
    )
    expect(page.locator(".scene .wire.picked")).to_have_count(0)


def test_clicking_the_type_of_a_wire_shows_the_class_on_the_map(page: Page) -> None:
    make_picked_wire(page)
    page.locator(".explain .wire-kind .link-end").click()

    expect(map_box(page, PRICE)).to_be_visible()
    expect(page.locator(".explain h2")).to_contain_text("Price")


def test_every_name_inside_a_type_is_its_own_link(page: Page) -> None:
    make_blueprint(page, SHELVES, "fn:shop/shelves.py:dearest")
    blueprint_node(page, "dearest").click()
    shown = page.locator(".explain .pin-kind").first

    expect(shown).to_have_text("dict[ShelfId, list[Price]]")
    expect(shown.locator(".link-end")).to_have_text(["ShelfId", "Price"])
    shown.locator(".link-end").first.click()
    expect(page.locator(".tree-row.active")).to_have_attribute(
        "data-id", "c:shop/shelves.py:ShelfId"
    )


def test_a_long_type_is_not_squeezed_beside_a_long_name(page: Page) -> None:
    make_blueprint(page, SHELVES, "fn:shop/shelves.py:dearest")
    blueprint_node(page, "dearest").click()
    box = page.locator(".explain .pin-kind").first.bounding_box()

    assert box is not None
    assert box["width"] > 200 and box["height"] < 40


def test_a_call_node_links_to_the_function_it_runs(page: Page) -> None:
    make_blueprint(page, ORDERS, "fn:shop/orders.py:best")
    blueprint_node(page, "cheapest").click()
    page.locator(".explain .node-links .link-end").click()

    expect(map_box(page, "fn:shop/pricing.py:cheapest")).to_be_visible()


def test_a_node_that_sets_a_property_links_to_it(page: Page) -> None:
    make_constructor_blueprint(page)
    blueprint_node(page, "Set self.price").click()

    expect(page.locator(".explain .node-links .link-end")).to_have_attribute(
        "data-map-link", "f:shop/orders.py:Order.price"
    )


def test_the_start_node_lists_the_calls_to_the_function(page: Page) -> None:
    make_blueprint(page, DESK, "fn:shop/desk.py:take_order")
    page.locator(".scene .node.k-entry").click()
    page.locator(".explain .call-row", has_text="quote").click()

    expect_unfolded_in(page, "take_order", "quote")


def test_hovering_a_wire_shows_it_in_the_pane_not_a_card(page: Page) -> None:
    make_blueprint(page, ORDERS, "fn:shop/orders.py:best")
    point_at(page, page.locator(".scene .wire-hit").first)

    expect(page.locator(".explain .kind").first).to_have_text("Wire")
    expect(page.locator(".wire-card")).to_have_count(0)


def test_folds_made_in_the_tree_during_a_blueprint_show_on_the_map_afterwards(
    page: Page,
) -> None:
    make_blueprint(page, ORDERS, "fn:shop/orders.py:best")
    tree_row(page, PRICING).locator(".chev").click()
    page.locator('button[title="Back (Alt+←)"]').click()

    expect(map_box(page, "cls:shop/pricing.py:Price")).to_have_count(1)


def test_opening_the_call_that_passes_a_parameter_unfolds_the_function_there(
    page: Page,
) -> None:
    make_blueprint(page, DESK, "fn:shop/desk.py:take_order")
    call_site(page, "price").click()

    expect_unfolded_in(page, "take_order", caller="quote")
    expect(arrived_at(page)).to_have_text("chosen")


def test_opening_the_call_a_return_goes_to_marks_the_result(page: Page) -> None:
    make_blueprint(page, DESK, "fn:shop/desk.py:take_order")
    page.locator(".scene .node.k-return .call-site").click()

    expect_unfolded_in(page, "take_order", caller="quote")
    expect(arrived_at(page)).to_have_attribute("data-pin", "out:order")


def test_opening_the_call_to_a_constructor_goes_to_where_the_class_is_made(
    page: Page,
) -> None:
    make_constructor_blueprint(page)
    call_site(page, "price").click()

    expect_unfolded_in(page, "Order.__init__", caller="take_order")
    expect(arrived_at(page)).to_have_text("price")


def test_following_calls_outwards_keeps_the_functions_inside_unfolded(
    page: Page,
) -> None:
    make_constructor_blueprint(page)
    call_site(page, "price").click()
    expect_unfolded_in(page, "Order.__init__", caller="take_order")
    page.locator(".scene .node.k-entry").first.locator(".call-site").last.click()

    expect_unfolded_in(page, "take_order", caller="quote")
    expect(page.locator(".embed .embed")).to_contain_text("Order.__init__")


def test_going_back_from_a_call_site_returns_to_the_function_inside_it(
    page: Page,
) -> None:
    make_blueprint(page, DESK, "fn:shop/desk.py:take_order")
    call_site(page, "price").click()
    expect_unfolded_in(page, "take_order", caller="quote")
    page.locator('button[title="Back (Alt+←)"]').click()

    expect_blueprint_of(page, "take_order")


def test_opening_the_call_from_an_unfolded_function_stays_in_the_caller(
    page: Page,
) -> None:
    make_blueprint(page, DESK, "fn:shop/desk.py:quote")
    blueprint_node(page, "take_order").locator("[data-unfold]").click()
    page.locator('.embed [data-call-site="price"]').click()

    expect(page.locator(".crumbs .here")).to_have_text("quote")
    expect(arrived_at(page)).to_have_text("chosen")


def test_a_function_called_from_several_places_lists_each_call(page: Page) -> None:
    make_blueprint(page, ORDERS, "m:shop/orders.py:Order.cost", inside=ORDER)
    call_site(page, "").click()

    rows = page.locator(".call-sites .call-row")
    expect(rows).to_have_text(["quoteshop/desk.py:11", "summaryshop/report.py:5"])
    rows.last.click()
    expect_unfolded_in(page, "Order.cost", caller="summary")


def test_a_function_nothing_calls_says_no_caller_was_found(page: Page) -> None:
    make_blueprint(page, NOTES, "fn:notes/text.py:shout")
    call_site(page, "words").click()

    expect(page.locator(".call-sites")).to_contain_text("No caller found")


def test_an_overriding_method_lists_calls_made_through_its_base(page: Page) -> None:
    make_blueprint(page, OFFERS, "m:shop/offers.py:Discount.apply", inside=DISCOUNT)
    call_site(page, "total").click()

    rows = page.locator(".call-sites .call-row")
    expect(rows).to_have_text(
        [
            "DoubleDiscount.applyshop/offers.py:16",
            "chargeshop/offers.py:20through Offer.apply",
        ]
    )


def test_opening_a_call_through_a_base_unfolds_the_overriding_method(
    page: Page,
) -> None:
    make_blueprint(page, OFFERS, "m:shop/offers.py:Discount.apply", inside=DISCOUNT)
    call_site(page, "total").click()
    page.locator(".call-row", has_text="charge").click()

    expect_unfolded_in(page, "Discount.apply", caller="charge")
    expect(page.locator(".embed-through")).to_have_text("one way to run Offer.apply")
    expect(arrived_at(page)).to_have_text("amount")


def test_a_super_call_to_the_base_is_not_a_call_to_the_overriding_method(
    page: Page,
) -> None:
    make_blueprint(
        page,
        OFFERS,
        "m:shop/offers.py:DoubleDiscount.apply",
        inside=DOUBLE_DISCOUNT,
    )
    call_site(page, "total").click()

    expect(page.locator(".call-sites .call-row")).to_have_text(
        ["chargeshop/offers.py:20through Offer.apply"]
    )


def make_picked_wire(page: Page) -> None:
    make_blueprint(page, ORDERS, "fn:shop/orders.py:best")
    blueprint_node(page, "cheapest").click()
    page.locator(".explain .pin-list").first.locator(
        ".link-end", has_text="prices"
    ).last.click()


def make_constructor_blueprint(page: Page) -> None:
    make_blueprint(page, ORDERS, "m:shop/orders.py:Order.__init__", inside=ORDER)


def make_files(root: Path, files: dict[str, str]) -> Path:
    for relative, source in files.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(dedent(source).lstrip())
    return root


def make_blueprint(
    page: Page, module: str, function: str, inside: str | None = None
) -> None:
    tree_row(page, module).locator(".chev").click()
    if inside is not None:
        tree_row(page, inside).locator(".chev").click()
    tree_row(page, function).locator(".tree-item").click()
    expect(page.locator(".scene .node").first).to_be_visible()


def find(page: Page, text: str) -> None:
    page.locator("button[data-find]").click()
    page.locator("#palette-input").fill(text)
    page.locator("#palette-input").press("Enter")


def make_class_pattern(name: str) -> re.Pattern[str]:
    return re.compile(rf"(^|\s){name}(\s|$)")


def tree_row(page: Page, node: str) -> Locator:
    return page.locator(f'.panel.left .tree-row[data-id="{node}"]')


def map_box(page: Page, node: str) -> Locator:
    return page.locator(f'#app .package-scene .nb[data-id="{node}"]')


def folder_heading(page: Page, node: str) -> Locator:
    return page.locator(f'#app .package-scene .pd-folder[data-id="{node}"] > .nhead')


def pane_link(page: Page, node: str) -> Locator:
    return page.locator(f'.explain [data-link="{node}"]')


def blueprint_node(page: Page, title: str) -> Locator:
    return page.locator(f'.scene .node[title$=": {title}"]').first


def call_site(page: Page, parameter: str) -> Locator:
    return page.locator(f'.scene .node.k-entry [data-call-site="{parameter}"]').first


def arrived_at(page: Page) -> Locator:
    return page.locator(".scene .arrived")


def point_at_ribbon(page: Page, link: str) -> None:
    point_at(page, page.locator(f'.rel-hit[data-link="{link}"]'))


def point_at(page: Page, path: Locator) -> None:
    point = path.evaluate("""(hit) => {
            const at = hit.getPointAtLength(hit.getTotalLength() / 2);
            const m = hit.getScreenCTM();
            return { x: at.x * m.a + m.e, y: at.y * m.d + m.f };
        }""")
    page.mouse.move(point["x"], point["y"])


def expect_shown(page: Page, shown: list[str], hidden: list[str]) -> None:
    for node in shown:
        expect(map_box(page, node)).to_have_count(1)
        expect(tree_row(page, node)).to_have_count(1)
    for node in hidden:
        expect(map_box(page, node)).to_have_count(0)
        expect(tree_row(page, node)).to_have_count(0)


def expect_collapsed(page: Page, node: str) -> None:
    expect(map_box(page, node)).to_have_class(make_class_pattern("leaf"))
    expect(tree_row(page, node).locator(".chev")).to_have_text("▸")
    expect(
        page.locator(f'.panel.left .tree-row[data-id^="m:{node[4:]}."]')
    ).to_have_count(0)


def expect_folded(page: Page, node: str) -> None:
    expect(map_box(page, node)).to_have_class(make_class_pattern("leaf"))
    expect(tree_row(page, node).locator(".chev")).to_have_text("▸")


def expect_connection_in_pane(page: Page, start: str, end: str, symbol: str) -> None:
    title = page.locator(".explain .link-title").first
    expect(title).to_contain_text(start)
    expect(title).to_contain_text(end)
    expect(page.locator(".explain .link-atoms").first).to_contain_text(symbol)


def expect_unfolded_in(page: Page, function: str, caller: str) -> None:
    expect(page.locator(".crumbs .here")).to_have_text(caller)
    expect(page.locator(".scene .embed-label").first).to_contain_text(function)


def expect_blueprint_of(page: Page, function: str) -> None:
    expect(page.locator(".crumbs .here")).to_have_text(function)
    expect(page.locator(".scene .node.k-entry")).to_have_count(1)
