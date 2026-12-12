"""Walk the same Playwright board flow (play, draw, drag, end turn, flip) on two running servers and print each step's observations side by side."""
import argparse
import urllib.parse

from playwright.sync_api import sync_playwright


def walk(base):
    observations = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1400, "height": 900})
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(base + "/")
        observations.append(("band title", page.title()))
        page.goto(base + "/MMM/title/")
        page.click("form[action$='/play/'] button")
        page.click("form[action$='confirm'] button")
        path = urllib.parse.urlsplit(page.url).path
        observations.append(("board", path))
        page.click("button.draw")
        page.wait_for_function(f"()=>location.pathname==='{path}' && document.querySelector('.hand li.cardContainer[draggable=true]')")
        hand_card = page.locator(".hand li.cardContainer[draggable=true]").first
        card_id = hand_card.get_attribute("data-card-id")
        hand_card.drag_to(page.locator("#drop-zone-2"))
        observations.append(("hologram", page.locator("#playerBoard li.lane.Speed .hologramRow li.cardContainer").count()))
        observations.append(("drag cookie", [urllib.parse.unquote(cookie["value"]) for cookie in context.cookies() if cookie["name"] == card_id]))
        page.click("button.end-turn")
        page.wait_for_function("()=>document.querySelector('#turnPhase')?.dataset.phase==='enemy'")
        observations.append(("enemy loading cards", page.locator("li.cardContainer.loading").count()))
        card = f"#playerBoard li.lane.Speed .cardRow li.cardContainer:has(input[name=card_id][value='{card_id}'])"
        page.wait_for_function(f"()=>!document.querySelector('#turnPhase[data-phase=enemy]') && document.querySelector(\"{card}.faceDown:not(.blocked)\")", timeout=60000)
        page.click(card)
        observations.append(("flip cookie", [urllib.parse.unquote(cookie["value"]) for cookie in context.cookies() if cookie["name"] == card_id]))
        page.click("button.draw")
        page.wait_for_function(f"()=>location.pathname==='{path}' && document.readyState==='complete' && document.querySelector(\"#playerBoard li.lane.Speed li.cardContainer[data-card-id='{card_id}']:not(.faceDown)\")")
        observations.append(("server revealed", True))
        observations.append(("page errors", errors))
        browser.close()
    return observations


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("base_a", nargs="?", default="http://127.0.0.1:8781", help="default: %(default)s")
parser.add_argument("base_b", nargs="?", default="http://127.0.0.1:8782", help="default: %(default)s")
args = parser.parse_args()
for step_a, step_b in zip(walk(args.base_a.rstrip("/")), walk(args.base_b.rstrip("/"))):
    print("same" if step_a == step_b else "DIFF", step_a, step_b if step_a != step_b else "")
