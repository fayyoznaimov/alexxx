import os, time, logging, re
from datetime import datetime, timedelta
import requests
from bs4 import BeautifulSoup
from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv
try:
    from telegram import Bot
except Exception:
    Bot = None

from core_logic import WatchCore

load_dotenv()

MODE = os.getenv("MODE", "auto").lower()
MYFX_EMAIL = os.getenv("MYFX_EMAIL")
MYFX_PASSWORD = os.getenv("MYFX_PASSWORD")
ACCOUNT_ID = os.getenv("ACCOUNT_ID")
ACCOUNT_URL = os.getenv("ACCOUNT_URL")
TG_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TG_CHAT = os.getenv("TELEGRAM_CHAT_ID")
POLL_SECONDS = int(os.getenv("POLL_SECONDS", "10"))
EPSILON_PCT = float(os.getenv("EPSILON_PCT", "0.1"))
CONFIRM_SECONDS = int(os.getenv("CONFIRM_SECONDS", "20"))
REQ_TIMEOUT = int(os.getenv("REQUEST_TIMEOUT", "25"))
TEST_MODE = os.getenv("TEST_MODE", "false").lower() == "true"

API = "https://www.myfxbook.com/api"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("watchbot")

class Notifier:
    def __init__(self):
        self.test_mode = TEST_MODE or not TG_TOKEN or not TG_CHAT
        self.bot = None
        if not self.test_mode and Bot is not None:
            try:
                self.bot = Bot(TG_TOKEN)
            except Exception as e:
                self.test_mode = True
                log.warning("Telegram init failed, TEST_MODE on: %s", e)
    def send(self, text: str):
        if self.test_mode or self.bot is None:
            print(text)
        else:
            try:
                self.bot.send_message(chat_id=TG_CHAT, text=text)
            except Exception as e:
                log.exception("Telegram send failed: %s", e)

notifier = Notifier()
core = WatchCore(notifier, EPSILON_PCT, POLL_SECONDS, CONFIRM_SECONDS)

session_id = None

def myfx_login():
    global session_id
    r = requests.get(f"{API}/login.json", params={"email": MYFX_EMAIL, "password": MYFX_PASSWORD}, timeout=REQ_TIMEOUT)
    r.raise_for_status()
    data = r.json()
    if data.get("error"):
        raise RuntimeError(f"Login failed: {data}")
    session_id = data["session"]

def myfx_logout():
    global session_id
    if not session_id:
        return
    try:
        requests.get(f"{API}/logout.json", params={"session": session_id}, timeout=REQ_TIMEOUT)
    except Exception:
        pass
    session_id = None

def myfx_get(endpoint, **params):
    if not session_id:
        myfx_login()
    params = {"session": session_id, **params}
    r = requests.get(f"{API}/{endpoint}.json", params=params, timeout=REQ_TIMEOUT)
    r.raise_for_status()
    data = r.json()
    if data.get("error") and "session" in str(data).lower():
        myfx_login()
        params["session"] = session_id
        data = requests.get(f"{API}/{endpoint}.json", params=params, timeout=REQ_TIMEOUT).json()
    return data

def api_read_equity_balance():
    if not ACCOUNT_ID:
        raise RuntimeError("ACCOUNT_ID required for api mode")
    data = myfx_get("get-watched-accounts")
    accs = data.get("watchedAccounts") or data.get("accounts") or []
    for a in accs:
        if str(a.get("id")) == str(ACCOUNT_ID):
            bal = a.get("balance")
            eq = a.get("equity")
            if bal is None or eq is None:
                break
            return float(bal), float(eq)
    data = myfx_get("get-my-accounts")
    for a in data.get("accounts", []):
        if str(a.get("id")) == str(ACCOUNT_ID):
            bal = a.get("balance")
            eq = a.get("equity")
            if bal is None or eq is None:
                break
            return float(bal), float(eq)
    raise RuntimeError("API не вернул balance/equity.")

def public_read_equity_balance():
    if not ACCOUNT_URL:
        raise RuntimeError("ACCOUNT_URL is required for public mode")
    headers = {"User-Agent": "Mozilla/5.0"}
    r = requests.get(ACCOUNT_URL, headers=headers, timeout=REQ_TIMEOUT)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "lxml")
    text = soup.get_text(" ", strip=True)
    def parse_money(val: str):
        nums = re.findall(r"[\d\.,]+", val.replace("\xa0", " "))
        if not nums: 
            return None
        raw = nums[-1].replace(" ", "").replace(",", "")
        try:
            return float(raw)
        except:
            raw2 = raw.replace(".", "").replace(",", ".")
            try:
                return float(raw2)
            except:
                return None
    bal = eq = None
    m_bal = re.search(r"Balance\s*[:\-]?\s*([$€£])?\s*([\d\s\.,]+)", text, re.I)
    if m_bal:
        bal = parse_money(m_bal.group(0))
    m_eq = re.search(r"Equity\s*[:\-]?\s*([$€£])?\s*([\d\s\.,]+)", text, re.I)
    if m_eq:
        eq = parse_money(m_eq.group(0))
    if bal is None and eq is None:
        raise RuntimeError("Не удалось распарсить Balance/Equity.")
    return bal, eq

def read_once():
    errors = []
    if MODE in ("auto", "api"):
        try:
            if not (MYFX_EMAIL and MYFX_PASSWORD):
                raise RuntimeError("Нет MYFX_EMAIL/MYFX_PASSWORD для API.")
            bal, eq = api_read_equity_balance()
            log.info("API: balance=%.2f equity=%.2f", bal, eq)
            return bal, eq
        except Exception as e:
            errors.append(f"api: {e}")
    if MODE in ("auto", "public"):
        try:
            bal, eq = public_read_equity_balance()
            log.info("PUBLIC: balance=%s equity=%s", bal, eq)
            return bal, eq
        except Exception as e:
            errors.append(f"public: {e}")
    raise RuntimeError(" | ".join(errors) if errors else "Нет доступного backend")

def job():
    try:
        bal, eq = read_once()
        core.process_sample(bal, eq)
    except Exception as e:
        log.exception(e)
        notifier.send(f"❌ Ошибка мониторинга: {e}")

if __name__ == "__main__":
    try:
        notifier.send(f"🤖 Watchbot запущен. Режим: {MODE.upper()} | TEST_MODE={'ON' if notifier.test_mode else 'OFF'}")
        try:
            bal, eq = read_once()
            core.process_sample(bal, eq)
        except Exception as e:
            notifier.send(f"⚠️ Первый запуск без данных: {e}")
        sched = BackgroundScheduler()
        sched.add_job(job, "interval", seconds=POLL_SECONDS, max_instances=1, coalesce=True)
        sched.start()
        while True:
            time.sleep(3600)
    finally:
        try:
            myfx_logout()
        except Exception:
            pass
