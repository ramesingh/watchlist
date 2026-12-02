import json
import os
import datetime
import re
import glob
import requests
from bs4 import BeautifulSoup
import yfinance as yf

DEFAULT_US_TICKERS = [
    "AAPL", "MSFT", "NVDA", "GOOGL", "ANT", "COST", "ADBE",
    "SNPS", "CDNS", "AMZN", "META", "TSLA", "AVGO", "BRK-B", "V"
]

DEFAULT_INDIA_TICKERS = {
    "RELIANCE": "RELIANCE.NS",
    "TCS": "TCS.NS",
    "INFY": "INFY.NS",
    "HDFCBANK": "HDFCBANK.NS",
    "ICICIBANK": "ICICIBANK.NS",
    "NSE": "544937.BO",
    "BSE": "BSE.NS",
    "TRENT": "TRENT.NS",
    "DMART": "DMART.NS",
    "ITC": "ITC.NS",
    "BHARTIARTL": "BHARTIARTL.NS",
    "BAJFINANCE": "BAJFINANCE.NS",
    "SUNPHARMA": "SUNPHARMA.NS",
    "PIDILITIND": "PIDILITIND.NS",
    "CAMS": "CAMS.NS",
    "HDFCAMC": "HDFCAMC.NS",
    "ABBOTINDIA": "ABBOTINDIA.NS",
    "BRITANNIA": "BRITANNIA.NS",
    "CDSL": "CDSL.NS",
    "NSDL": "NSDL.BO",
    "ETERNAL": "ETERNAL.NS",
    "GILLETTE": "GILLETTE.NS",
    "HINDUNILVR": "HINDUNILVR.NS",
    "IRCTC": "IRCTC.NS",
    "JIOFIN": "JIOFIN.NS",
    "KWIL": "KWIL.NS",
    "LENSKART": "LENSKART.NS",
    "MUTHOOTFIN": "MUTHOOTFIN.NS",
    "NESTLEIND": "NESTLEIND.NS",
    "PGHH": "PGHH.NS",
    "PROTEAN": "PROTEAN.NS",
    "URBANCO": "URBANCO.NS",
    "WAAREERTL": "WAAREERTL.NS"
}

def load_custom_tickers():
    """
    Checks for watchlist_backup.json (or newest watchlist_backup*.json in the
    current folder or ~/Downloads) exported from stock_watchlist-v6.html so any
    custom tickers added in the UI are automatically fetched daily too.
    """
    us_set = set(DEFAULT_US_TICKERS)
    india_map = dict(DEFAULT_INDIA_TICKERS)

    candidates = []
    for folder in [".", os.path.expanduser("~/Downloads")]:
        candidates.extend(glob.glob(os.path.join(folder, "watchlist_backup*.json")))

    if not candidates:
        return sorted(us_set), india_map

    latest_file = max(candidates, key=os.path.getmtime)
    try:
        with open(latest_file, "r", encoding="utf-8") as f:
            data = json.load(f)

        for item in data.get("US", []):
            t = str(item.get("ticker", "")).strip().upper()
            if t:
                us_set.add("BRK-B" if t == "BRK.B" else t)

        for item in data.get("INDIA", []):
            t = str(item.get("ticker", "")).strip().upper()
            ex = str(item.get("ex", "")).strip().upper()
            if not t:
                continue
            if t in india_map:
                continue
            if t.isdigit():
                india_map[t] = f"{t}.BO"
            elif "BSE" in ex and "NSE" not in ex:
                code_match = re.search(r"(\d{6})", ex)
                india_map[t] = f"{code_match.group(1)}.BO" if code_match else f"{t}.BO"
            else:
                india_map[t] = f"{t}.NS"

        print(f"Loaded custom watchlist tickers from: {latest_file}")
    except Exception as e:
        print(f"Warning: could not parse {latest_file}: {e}")

    return sorted(us_set), india_map

def fetch_price(yf_symbol):
    try:
        ticker = yf.Ticker(yf_symbol)
        hist = ticker.history(period="5d")
        if not hist.empty:
            closes = hist["Close"].dropna()
            if not closes.empty:
                return round(float(closes.iloc[-1]), 2)
    except Exception as e:
        print(f"Warning: could not fetch {yf_symbol}: {e}")
    return None

def fetch_ibja_gold():
    url = "https://ibjarates.com/"
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
    }
    try:
        resp = requests.get(url, headers=headers, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        text = soup.get_text(" ", strip=True)
        matches = re.findall(r"(\d{2}/\d{2}/\d{4})\s+(\d{5,6})\s+(\d{5,6})", text)
        sessions = {}
        for dt, r999, _ in matches:
            val = int(r999)
            if dt not in sessions:
                sessions[dt] = {"date": dt, "am": val, "pm": val}
            else:
                sessions[dt]["pm"] = val
        ordered = list(sessions.values())
        if ordered:
            return ordered[:10]
    except Exception as e:
        print(f"Warning: could not fetch IBJA gold rates: {e}")
    return []

def main():
    us_tickers, india_tickers = load_custom_tickers()

    print(f"Fetching {len(us_tickers)} US stock prices...")
    us_prices = {}
    for sym in us_tickers:
        key = "BRK.B" if sym == "BRK-B" else sym
        price = fetch_price(sym)
        if price is not None:
            us_prices[key] = price

    print(f"Fetching {len(india_tickers)} India stock prices...")
    india_prices = {}
    for key, yf_sym in india_tickers.items():
        price = fetch_price(yf_sym)
        if price is not None:
            india_prices[key] = price
        elif yf_sym.endswith(".NS"):
            # Fallback to BSE suffix if NSE ticker is unavailable
            bo_price = fetch_price(f"{key}.BO")
            if bo_price is not None:
                india_prices[key] = bo_price

    print("Fetching IBJA 24K Gold rates...")
    gold_sessions = fetch_ibja_gold()

    payload = {
        "updated_at": datetime.datetime.now().strftime("%d %b %Y, %I:%M %p IST"),
        "us_prices": us_prices,
        "india_prices": india_prices,
        "gold_sessions": gold_sessions
    }

    with open("live_data.js", "w", encoding="utf-8") as f:
        f.write("window.LIVE_WATCHLIST_DATA = " + json.dumps(payload, indent=2) + ";\n")

    send_ntfy_alerts({"US": us_prices, "INDIA": india_prices})
    print(f"Done! Updated {len(us_prices)} US stocks, {len(india_prices)} India stocks, and {len(gold_sessions)} gold sessions.")

def send_ntfy_alerts(live_prices):
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    token = os.environ.get("GIST_TOKEN", "").strip()
    if not topic or not token:
        print("Skipping ntfy alert check (NTFY_TOPIC or GIST_TOKEN not set).")
        return

    gist_id = "9b931bfd9705abf7ea906151a921e3dd"
    gist_url = "/".join(["https:/", "api." + "github.com", "gists", gist_id])
    ntfy_url = "/".join(["https:/", "ntfy" + ".sh", topic])
    click_url = "/".join(["https:/", "ramesingh.github" + ".io", "watchlist", ""])

    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"token {token}"
    }

    try:
        res = requests.get(gist_url, headers=headers, timeout=15)
        res.raise_for_status()
        state = json.loads(res.json()["files"]["watchlist_state.json"]["content"])
    except Exception as e:
        print(f"Skipping ntfy alert check (Gist read failed): {e}")
        return

    new_triggers, active_buys, active_sells = [], [], []
    state_changed = False

    for market, cur_sym in [("US", "$"), ("INDIA", "₹")]:
        buy_threshold = 25 if market == "US" else 20
        default_wacc = 9.5 if market == "US" else 10.5

        for stock in state.get(market, []):
            ticker = stock.get("ticker", "")
            dcf = float(stock.get("dcf") or 0)
            old_price = float(stock.get("price") or 0)
            new_price = float(live_prices.get(market, {}).get(ticker) or old_price)
            if new_price <= 0 or dcf <= 0:
                continue

            wacc = float((stock.get("dcfParams") or {}).get("wacc") or default_wacc)
            is_bank = bool((stock.get("magicParams") or {}).get("isBank"))
            roic = stock.get("roic")
            roic_val = float(roic) if roic is not None else None
            prof_growth = float(stock.get("profGrowth") or 0)

            is_compounder = (not is_bank) and (roic_val is not None) and (roic_val >= 20) and (prof_growth > 0)
            sell_threshold = -50 if is_compounder else -20
            roic_breach = (not is_bank) and (roic_val is not None) and (roic_val < (wacc - 2.0))

            old_mos = ((dcf - old_price) / dcf) * 100
            new_mos = ((dcf - new_price) / dcf) * 100

            old_sig = "SELL" if (roic_breach or old_mos <= sell_threshold) else ("BUY" if old_mos >= buy_threshold else "HOLD")
            new_sig = "SELL" if (roic_breach or new_mos <= sell_threshold) else ("BUY" if new_mos >= buy_threshold else "HOLD")

            if new_sig == "BUY":
                active_buys.append(f"{ticker} ({cur_sym}{new_price:,.2f} vs DCF {cur_sym}{dcf:,.2f}, +{new_mos:.1f}%)")
            elif new_sig == "SELL":
                reason = f"ROIC {roic_val}% < WACC {wacc}%" if roic_breach else f"{new_mos:.1f}% MOS (limit {sell_threshold}%)"
                active_sells.append(f"{ticker} ({cur_sym}{new_price:,.2f}, {reason})")

            if new_sig != old_sig and new_sig in ("BUY", "SELL"):
                new_triggers.append(f"• {ticker}: {old_sig} → {new_sig} at {cur_sym}{new_price:,.2f}")

            if new_price != old_price:
                stock["price"] = new_price
                state_changed = True

    if state_changed:
        try:
            requests.patch(
                gist_url,
                headers=headers,
                json={"files": {"watchlist_state.json": {"content": json.dumps(state, indent=2)}}},
                timeout=15
            )
        except Exception as e:
            print(f"Gist price patch warning: {e}")

    lines = []
    if new_triggers:
        lines.append("🔔 NEW SIGNAL SHIFTS:")
        lines.extend(new_triggers)
    if active_buys:
        lines.append("\n✅ BUY ZONE (US ≥25% / IN ≥20% MOS):")
        lines.extend([f"• {b}" for b in active_buys])
    if active_sells:
        lines.append("\n🚨 SELL ZONE (≤-20% MOS or ROIC < WACC):")
        lines.extend([f"• {s}" for s in active_sells])

    if lines:
        requests.post(
            ntfy_url,
            data="\n".join(lines).encode("utf-8"),
            headers={
                "Title": "Watchlist Buy / Sell Alerts",
                "Tags": "chart_with_upwards_trend",
                "Click": click_url
            },
            timeout=15
        )
        print("Sent ntfy push notification.")
    else:
        print("No BUY or SELL alerts triggered.")

if __name__ == "__main__":
    main()
