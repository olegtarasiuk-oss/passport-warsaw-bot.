import os
import json
import urllib.request
import urllib.error
from datetime import datetime
from zoneinfo import ZoneInfo
from playwright.sync_api import sync_playwright

URL = "https://warszawa.pasport.org.ua/solutions/e-queue"
SERVICE = "Закордонний паспорт та (або) ID-картка"
NO_SLOTS = "всі місця зайняті"
def notify(message, chat_override=None):
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = chat_override or os.environ.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat:
        raise RuntimeError("Telegram secrets are not configured")
    data = json.dumps({"chat_id": chat, "text": message, "disable_web_page_preview": True}).encode()
    request = urllib.request.Request("https://api.telegram.org/bot" + token + "/sendMessage", data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            if not json.load(response).get("ok"):
                raise RuntimeError("Telegram rejected message")
    except Exception:
        raise RuntimeError("Telegram delivery failed") from None

def setup_chat():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("Telegram token is not configured")
    try:
        with urllib.request.urlopen("https://api.telegram.org/bot" + token + "/getMe", timeout=20) as response:
            bot_name = json.load(response)["result"]["username"]
        print("Connected bot: @" + bot_name)
        with urllib.request.urlopen("https://api.telegram.org/bot" + token + "/getUpdates", timeout=20) as response:
            result = json.load(response)
        if not result.get("ok"):
            raise RuntimeError("Telegram setup failed")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Telegram setup failed: HTTP {exc.code}. Check token if 401 or 404; webhook conflict if 409.") from None
    except Exception as exc:
        raise RuntimeError("Telegram connection failed: " + type(exc).__name__) from None
    chats = set()
    for update in result.get("result", []):
        message = update.get("message", {})
        chat = message.get("chat", {})
        if chat.get("type") == "private" and message.get("text", "").strip().split(" ", 1)[0].split("@", 1)[0] == "/start":
            chats.add(str(chat["id"]))
    if not chats:
        raise RuntimeError("Send /start to @" + bot_name + " and run setup again")
    for chat in chats:
        notify("Ваш Chat ID: " + chat + "\nДодайте його як TELEGRAM_CHAT_ID у GitHub Secrets.", chat)
    print("Chat setup instructions delivered.")

def options(select):
    return select.locator("option").evaluate_all(
        "(items) => items.filter(x => x.value && !x.disabled && x.textContent.trim() !== '- Обрати -').map(x => ({value: x.value, label: x.textContent.trim()}))"
    )

def check():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page(locale="uk-UA")
            response = page.goto(URL, wait_until="domcontentloaded", timeout=45000)
            if response is None:
                raise RuntimeError("Website returned no HTTP response")
            print(f"Appointment page HTTP status: {response.status}")
            if response.status >= 400:
                raise RuntimeError(f"Website unavailable: HTTP {response.status}. Availability unknown.")
            page.locator("select#service").select_option(label=SERVICE, timeout=30000)
            page.wait_for_function("""() => document.body.innerText.includes('всі місця зайняті') || Array.from(document.querySelectorAll('select#date option')).some(o => o.value && !o.disabled && o.textContent.trim() !== '- Обрати -')""", timeout=30000)
            if NO_SLOTS in page.locator("body").inner_text():
                return []
            dates = options(page.locator("select#date"))
            slots = []
            for day in dates[:3]:
                page.locator("select#date").select_option(day["value"])
                page.wait_for_function("""() => document.body.innerText.includes('всі місця зайняті') || Array.from(document.querySelectorAll('select#time option')).some(o => o.value && !o.disabled && o.textContent.trim() !== '- Обрати -')""", timeout=30000)
                if NO_SLOTS in page.locator("body").inner_text():
                    continue
                for time in options(page.locator("select#time")):
                    slots.append((day["label"], time["label"]))
            return slots
        finally:
            browser.close()

if __name__ == "__main__":
    if os.environ.get("SETUP_CHAT") == "true":
        setup_chat()
    elif os.environ.get("TEST_TELEGRAM") == "true":
        notify("✅ Бот підключено. Сповіщення працюють.")
    else:
        slots = check()
        if slots:
            checked = datetime.now(ZoneInfo("Europe/Warsaw")).strftime("%d.%m.%Y %H:%M")
            lines = ["🟢 Вільні терміни — Варшава", SERVICE, "Перевірено: " + checked]
            lines.extend(f"{day} — {time}" for day, time in slots[:25])
            lines.append(URL)
            notify("\n".join(lines))
            print("Confirmed slots; notification delivered.")
        else:
            print("No available slots.")
