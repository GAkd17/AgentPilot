"""Exercise both debuggers from a static project subdirectory in Chromium."""
import re
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright


class StaticFiles(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


def check(page, url):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def local_get(route):
        request = route.request
        if request.method == "GET" and request.url.startswith(url):
            route.continue_()
        else:
            errors.append(f"Unexpected request {request.method} {request.url}")
            route.abort()

    page.route(re.compile("^https?://"), local_get)

    def field(name):
        return page.locator(f"#algorithm-atlas [data-{name}]")

    def stopped():
        expect(field("verdict")).to_have_attribute(
            "data-status", re.compile("^(paused|pass|wrong|error|limit)$"), timeout=60000
        )

    def finish(result):
        field("gutter").locator('[aria-pressed=true]').evaluate_all("xs => xs.forEach(x => x.click())")
        stopped()
        if field("verdict").get_attribute("data-status") == "paused":
            field("go").click()
        expect(field("verdict")).to_have_attribute("data-status", result, timeout=60000)

    page.goto(url + "?problem=20&lang=en&runtime=python")
    stopped()
    expect(field("problem").locator("option")).to_have_count(100)
    expect(field("verdict")).to_contain_text("Breakpoint at line 7")
    stack = field("stage").locator("[data-stack-index] .aa-symbol-value")
    expect(stack).to_have_text(["(", "["])
    field("over").click()
    expect(stack).to_have_text(["("])
    field("back").click()
    expect(stack).to_have_text(["(", "["])
    finish("pass")
    reference = field("code").input_value()
    field("code").fill(reference.replace("stack.pop()", "stack.pop(0)"))
    finish("wrong")

    field("problem").select_option("11")
    stopped()
    field("runtime").select_option("cpp")
    stopped()
    # Once loaded, the compiler must also handle new edits without network access.
    page.context.set_offline(True)
    field("example").select_option("bug")
    stopped()
    field("go").focus()
    page.keyboard.press("F5")
    stopped()
    page.keyboard.press("F10")
    expect(field("width-expression")).to_have_text("v - u + 1 = 8")
    expect(field("stage").locator(".aa-ruler-label")).to_have_text(["Wall distance 7", "Code width 8"])
    finish("wrong")
    expect(field("verdict")).to_have_text("Returned 56. Expected 49")
    field("locate").click()
    expect(field("width-expression")).to_have_text("v - u + 1 = 8")
    fixed = field("code").input_value().replace("v - u + 1", "v - u")
    field("code").fill(fixed.replace("int best = 0;", "int best = 0"))
    stopped()
    expect(field("verdict")).to_contain_text("Compile error")
    expect(field("stale")).to_have_text("Last valid run")
    field("code").fill(fixed)
    finish("pass")
    expect(field("verdict")).to_contain_text("Returned 49")
    assert not errors, errors


if __name__ == "__main__":
    dist = Path(__file__).resolve().parent / "dist"
    if not (dist / "atlas-pages" / "index.html").is_file():
        raise SystemExit("Run python3 build.py first.")
    handler = partial(StaticFiles, directory=str(dist))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch()
        try:
            check(browser.new_page(reduced_motion="reduce"), f"http://127.0.0.1:{server.server_port}/atlas-pages/")
        finally:
            browser.close()
            server.shutdown()
    print("Python and C++ debugger checks passed.")
