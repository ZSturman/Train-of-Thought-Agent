"""The page in real browsers, as a first-time visitor uses it.

    pip install -e ".[dev,browser]"
    playwright install chromium firefox webkit
    pytest tests/browser

Set ``TOT_DEMO_URL`` to also test a running copy of the public demo.
"""

from __future__ import annotations

import json
import os
import struct
import threading
import zlib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("playwright", reason="browser tests need the 'browser' extra")
axe_module = pytest.importorskip("axe_core_python.sync_playwright")

from playwright.sync_api import Browser, ConsoleMessage, Page, expect, sync_playwright  # noqa: E402

from location_agent.ui import server as ui_server  # noqa: E402

START_TIMEOUT = 90_000  # the demo downloads Python on its first visit
DEMO = os.environ.get("TOT_DEMO_URL")
OpenPage = Callable[..., Page]


@pytest.fixture(scope="module", params=["chromium", "firefox", "webkit"])
def browser(request: pytest.FixtureRequest) -> Iterator[Browser]:
    with sync_playwright() as playwright:
        browser = getattr(playwright, request.param).launch()
        yield browser
        browser.close()


@pytest.fixture(params=["local", "demo"])
def address(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[str]:
    if request.param == "demo":
        if not DEMO:
            pytest.skip("TOT_DEMO_URL is not set")
        yield DEMO
        return
    server = ui_server.start(tmp_path, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server.url
    server.shutdown()
    server.server_close()


@pytest.fixture
def open_page(browser: Browser, address: str) -> Iterator[OpenPage]:
    """Open the page and fail the test if it logs an error or calls a stranger."""
    problems: list[str] = []
    contexts = []

    def opener(**options: Any) -> Page:
        context = browser.new_context(**options)
        contexts.append(context)
        page = context.new_page()
        page.on("pageerror", lambda error: problems.append(str(error)))
        page.on("console", check_message)
        page.on("request", lambda request: check_request(request.url))
        page.goto(address)
        expect(reply(page)).to_contain_text("I don't know any places yet", timeout=START_TIMEOUT)
        return page

    def check_message(message: ConsoleMessage) -> None:
        # Browsers log every refused request, including a name that is already in use.
        if message.type == "error" and "status of 400" not in message.text:
            problems.append(message.text)

    def check_request(url: str) -> None:
        if not url.startswith((address, "blob:", "data:", "https://cdn.jsdelivr.net/pyodide/")):
            problems.append(f"unexpected request: {url}")

    yield opener
    for context in contexts:
        context.close()
    assert problems == []


def reply(page: Page) -> Any:
    return page.locator("#reply")


def visit(page: Page, room: str) -> None:
    page.locator("#samples").get_by_role("button", name=room, exact=True).click()


def press(page: Page, name: str) -> None:
    page.get_by_role("button", name=name, exact=True).click()


def teach(page: Page, room: str) -> None:
    visit(page, room)
    press(page, "Teach it")
    expect(reply(page)).to_contain_text(f"is {room}")


def png(shade: int) -> bytes:
    """A plain 8 by 8 grey picture."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    rows = b"".join(b"\x00" + bytes([shade]) * 8 for _ in range(8))
    header = struct.pack(">IIBBBBB", 8, 8, 8, 0, 0, 0, 0)
    signature = b"\x89PNG\r\n\x1a\n"
    return (
        signature
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def test_teach_recognize_correct_and_remember(open_page: OpenPage) -> None:
    page = open_page()
    teach(page, "hallway")
    visit(page, "hallway")
    expect(reply(page)).to_contain_text("I think this is hallway.")
    expect(reply(page)).to_contain_text("80% sure")
    press(page, "Yes, that's right")
    expect(reply(page)).to_contain_text("I'll be more sure of hallway next time")

    # A new name: is it a new place, or a better name?
    visit(page, "hallway")
    press(page, "No, it isn't")
    page.get_by_label("Where are we, then?").fill("landing")
    press(page, "Correct it")
    expect(reply(page)).to_contain_text("I haven't heard of landing")
    press(page, "landing is a different place")
    expect(reply(page)).to_contain_text("0.34 is landing, not hallway")

    # A name it knows needs no such question.
    press(page, "Where is this?")
    expect(reply(page)).to_contain_text("I think this is landing.")
    press(page, "No, it isn't")
    page.get_by_label("Where are we, then?").fill("Hallway")
    press(page, "Correct it")
    expect(reply(page)).to_contain_text("0.34 is hallway, not landing")
    expect(reply(page)).to_contain_text("only example of landing")

    page.reload()
    expect(reply(page)).to_contain_text("I remember 2 places", timeout=START_TIMEOUT)


def test_organize_download_and_forget(open_page: OpenPage) -> None:
    page = open_page()
    teach(page, "kitchen")
    teach(page, "garden")
    expect(page.locator("#places option")).to_have_count(2)
    page.locator(".place-name", has_text="kitchen").click()

    press(page, "Rename")
    page.get_by_label("New name").fill("garden")
    page.locator("#dialog-ok").click()
    expect(page.locator("#dialog-error")).to_contain_text("already in use")
    page.get_by_label("New name").fill("<b>galley</b>")
    page.locator("#dialog-ok").click()
    expect(page.locator(".place-name").first).to_contain_text("<b>galley</b>")

    press(page, "Put inside another place")
    page.get_by_label("Bigger place").fill("garden")
    page.locator("#dialog-ok").click()
    expect(page.locator(".details")).to_contain_text("Inside")

    with page.expect_download() as download:
        press(page, "Download")
    saved = json.loads(Path(download.value.path()).read_text(encoding="utf-8"))
    assert len(saved["location_models"]) == 2

    press(page, "Forget")
    page.get_by_role("button", name="Cancel").click()
    expect(page.locator(".place-name")).to_have_count(2)
    press(page, "Forget")
    page.locator("#dialog-ok").click()
    expect(page.locator(".place-name")).to_have_count(1)
    press(page, "Forget everything")
    page.locator("#dialog-ok").click()
    expect(page.locator("#memory")).to_contain_text("Nothing yet")


def test_restore_downloaded_memory(open_page: OpenPage, address: str) -> None:
    page = open_page()
    restore = page.get_by_role("button", name="Restore memory", exact=True)
    if address != DEMO:
        expect(restore).to_have_count(0)
        return

    teach(page, "hallway")
    with page.expect_download() as download:
        press(page, "Download")
    exported = Path(download.value.path()).read_bytes()
    teach(page, "kitchen")
    current = page.evaluate("localStorage.getItem('tot-agent-memory')")
    dialog = page.get_by_role("dialog", name="Restore memory?")
    requests: list[str] = []
    page.on("request", lambda request: requests.append(request.url))

    def choose(contents: bytes) -> None:
        with page.expect_file_chooser() as chooser:
            restore.click()
        chooser.value.set_files(
            {"name": "location_memory.json", "mimeType": "application/json", "buffer": contents}
        )
        expect(dialog).to_be_visible()

    choose(exported)
    expect(dialog).to_contain_text("replace what this browser remembers")
    expect(dialog.get_by_role("button", name="Cancel")).to_be_focused()
    press(page, "Cancel")
    expect(restore).to_be_focused()
    expect(page.locator(".place-name")).to_have_count(2)

    choose(b'{"not": "memory"}')
    press(page, "Restore")
    expect(dialog.get_by_role("alert")).to_contain_text("not a Train of Thought")
    press(page, "Cancel")

    page.evaluate("""() => {
        window.originalSetItem = Storage.prototype.setItem;
        Storage.prototype.setItem = () => { throw new Error("storage disabled"); };
    }""")
    choose(exported)
    press(page, "Restore")
    expect(dialog.get_by_role("alert")).to_contain_text("could not save")
    press(page, "Cancel")
    expect(page.locator(".place-name")).to_have_count(2)
    assert page.evaluate("localStorage.getItem('tot-agent-memory')") == current

    page.evaluate("() => { Storage.prototype.setItem = window.originalSetItem; }")
    choose(exported)
    press(page, "Restore")
    expect(dialog).to_be_hidden()
    expect(page.locator(".place-name strong")).to_have_text(["hallway"])
    assert page.evaluate("localStorage.getItem('tot-agent-memory')") == exported.decode("utf-8")
    assert requests == []
    page.reload()
    expect(reply(page)).to_contain_text("I remember 1 place.", timeout=START_TIMEOUT)
    visit(page, "hallway")
    expect(reply(page)).to_contain_text("I think this is hallway.")


def test_photo_becomes_a_brightness(open_page: OpenPage) -> None:
    page = open_page()
    photo = page.locator("#photo-file")
    photo.set_input_files({"name": "grey.png", "mimeType": "image/png", "buffer": png(128)})
    expect(page.locator("#photo-hint")).to_contain_text("Average brightness of this photo: 0.5.")
    expect(reply(page)).to_contain_text("I don't know this place yet")
    photo.set_input_files({"name": "notes.txt", "mimeType": "text/plain", "buffer": b"hello"})
    expect(page.locator("#photo-hint")).to_contain_text("could not be read as a picture")


def test_touch_does_not_open_a_keyboard_over_the_question(
    open_page: OpenPage, browser: Browser
) -> None:
    page = open_page(viewport={"width": 390, "height": 664}, has_touch=True)
    if not page.evaluate("matchMedia('(pointer: coarse)').matches"):
        pytest.skip("this browser does not imitate a touch screen")
    page.locator("#samples").get_by_role("button", name="hallway", exact=True).tap()
    expect(reply(page)).to_contain_text("What is this place called?")
    expect(page.locator("#place-name")).not_to_be_focused()
    expect(page.get_by_role("button", name="Teach it")).to_be_in_viewport()

    slider = page.locator("#brightness")
    slider.scroll_into_view_if_needed()
    box = slider.bounding_box()
    assert box is not None

    def at(share: float) -> dict[str, float]:
        x = box["x"] + 14 + share * (box["width"] - 28)
        return {"x": x, "y": box["y"] + box["height"] / 2}

    page.touchscreen.tap(**at(0.8))
    expect(slider).to_have_value("0.8")
    if browser.browser_type.name == "chromium":  # the only one that can send a real drag
        touch = page.context.new_cdp_session(page)
        for kind, points in (
            ("touchStart", [at(0.1)]),
            ("touchMove", [at(0.3)]),
            ("touchMove", [at(0.5)]),
            ("touchEnd", []),
        ):
            touch.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})
        expect(slider).to_have_value("0.5")

    teach(page, "kitchen")
    expect(page.locator("#places option")).to_have_count(0)
    page.locator(".place-name", has_text="kitchen").tap()
    press(page, "Rename")
    dialog = page.get_by_role("dialog").bounding_box()
    assert dialog is not None and dialog["y"] + dialog["height"] < 664 / 2  # above the keyboard


def test_works_with_the_keyboard_alone(open_page: OpenPage) -> None:
    page = open_page()
    page.locator("#brightness").focus()
    page.keyboard.press("ArrowRight")
    expect(page.locator("#reading")).to_contain_text("0.26")
    page.locator("#ask").focus()
    page.keyboard.press("Enter")
    expect(page.get_by_label("What is this place called?")).to_be_focused()
    page.keyboard.press("Enter")
    page.keyboard.type("study")
    page.keyboard.press("Enter")
    expect(reply(page)).to_contain_text("0.26 is study")
    page.locator(".place-name").focus()
    page.keyboard.press("Enter")
    expect(page.locator(".place-name")).to_be_focused()
    expect(page.locator(".place-name")).to_have_attribute("aria-expanded", "true")


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("width", [320, 768, 1280])
def test_fits_and_is_accessible(open_page: OpenPage, scheme: str, width: int) -> None:
    page = open_page(viewport={"width": width, "height": 800}, color_scheme=scheme)
    teach(page, "bedroom")
    page.locator(".place-name").click()
    visit(page, "bedroom")
    expect(reply(page)).to_contain_text("I think this is bedroom")
    assert page.evaluate("document.documentElement.scrollWidth") <= width
    violations = axe_module.Axe().run(page)["violations"]
    assert [(item["id"], [node["html"] for node in item["nodes"]]) for item in violations] == []
