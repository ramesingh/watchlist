import json
import os
import datetime
import re
import glob
import requests
import statistics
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

def fetch_moving_averages(ticker_map):
    """Returns {ticker: {'dma50': float, 'dma200': float, 'high52': float, 'low52': float}} using 1y daily bars."""
    dma_map = {}
    if not ticker_map:
        return dma_map

    items = [(t, t.replace(".", "-")) for t in ticker_map] if isinstance(ticker_map, list) else list(ticker_map.items())
    yf_to_ticker = {yf_sym: t for t, yf_sym in items}
    yf_syms = list(yf_to_ticker.keys())

    try:
        hist = yf.download(yf_syms, period="1y", interval="1d", group_by="ticker", progress=False, threads=True)
        if hist is None or hist.empty:
            return dma_map

        for yf_sym, ticker in yf_to_ticker.items():
            try:
                df = hist if len(yf_syms) == 1 else hist[yf_sym]
                closes = df["Close"].dropna()
                if len(closes) >= 200:
                    dma50 = round(float(closes.iloc[-50:].mean()), 2)
                    dma200 = round(float(closes.iloc[-200:].mean()), 2)
                    highs = df["High"].dropna() if "High" in df else closes
                    lows = df["Low"].dropna() if "Low" in df else closes
                    high52 = round(float(highs.iloc[-252:].max()), 2)
                    low52 = round(float(lows.iloc[-252:].min()), 2)
                    dma_map[ticker] = {
                        "dma50": dma50,
                        "dma200": dma200,
                        "high52": high52,
                        "low52": low52
                    }
            except Exception:
                continue
    except Exception as e:
        print(f"DMA & 52W batch fetch failed: {e}")

    return dma_map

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
    
    # 3. Fetch dynamic DCF fundamentals (baseFcf, netCash, shares, 20%-haircut median growth)
    print("Fetching dynamic DCF fundamentals...")
    dcf_fundamentals = {"US": {}, "INDIA": {}}

    for ticker in DEFAULT_US_TICKERS:
        if ticker in us_prices:
            yf_sym = ticker.replace(".", "-")
            data = fetch_dynamic_dcf_inputs(yf_sym, "US")
            if data:
                dcf_fundamentals["US"][ticker] = data

    # Part 1: Run the Fallback for Every Active Gist Ticker When yfinance Misses It
    for ticker, yf_sym in DEFAULT_INDIA_TICKERS.items():
        if ticker in india_prices:
            data = fetch_dynamic_dcf_inputs(yf_sym, "INDIA")
        else:
            # Generic fallback for ANY Indian stock where yfinance returned no price
            data = fetch_screener_india_fallback(ticker, yf_sym)
            if data.get("price"):
                india_prices[ticker] = data["price"]
        if data:
            dcf_fundamentals["INDIA"][ticker] = data

    # For any Indian ticker that yfinance missed (like "NSE": "544937.BO"), call fetch_screener_india_fallback
    # and for US ticker call fetch_us_ipo_fallback()
    for ticker in DEFAULT_US_TICKERS:
        if ticker not in us_prices:
            fb = fetch_us_ipo_fallback(ticker)
            if fb.get("price"):
                us_prices[ticker] = fb["price"]
            if fb:
                dcf_fundamentals["US"][ticker] = fb

    for ticker, yf_sym in DEFAULT_INDIA_TICKERS.items():
        if ticker not in india_prices:
            fb = fetch_screener_india_fallback(ticker, yf_sym)
            if fb.get("price"):
                india_prices[ticker] = fb["price"]
            if fb:
                dcf_fundamentals["INDIA"][ticker] = fb
    
    print("Fetching IBJA 24K Gold rates...")
    gold_sessions = fetch_ibja_gold()

    payload = {
        "updated_at": datetime.datetime.now().strftime("%d %b %Y, %I:%M %p IST"),
        "us_prices": us_prices,
        "india_prices": india_prices,
        "gold_sessions": gold_sessions,
        "dcfFundamentals": dcf_fundamentals
    }

    with open("live_data.js", "w", encoding="utf-8") as f:
        f.write("window.LIVE_WATCHLIST_DATA = " + json.dumps(payload, indent=2) + ";\n")

    print("Fetching 50/200 DMA & 52-week high/low levels...")
    dma_data = {
        "US": fetch_moving_averages(DEFAULT_US_TICKERS),
        "INDIA": fetch_moving_averages(DEFAULT_INDIA_TICKERS)
    }

    send_ntfy_alerts({"US": us_prices, "INDIA": india_prices}, dcf_fundamentals, dma_data)
    print(f"Done! Updated {len(us_prices)} US stocks, {len(india_prices)} India stocks, and {len(gold_sessions)} gold sessions.")

def compute_dcf_per_share(dp):
    base_fcf = float(dp.get("baseFcf") or 0)
    g = float(dp.get("growth") or 10) / 100.0
    years = int(dp.get("years") or 5)
    wacc = float(dp.get("wacc") or 10) / 100.0
    term = float(dp.get("terminal") or 3) / 100.0
    net_cash = float(dp.get("netCash") or 0)
    shares = float(dp.get("shares") or 1)
    if base_fcf <= 0 or shares <= 0 or wacc <= term:
        return 0.0

    pv_fcf = 0.0
    fcf = base_fcf
    for yr in range(1, years + 1):
        fcf *= (1.0 + g)
        pv_fcf += fcf / ((1.0 + wacc) ** yr)

    term_val = (fcf * (1.0 + term)) / (wacc - term)
    pv_term = term_val / ((1.0 + wacc) ** years)
    return round((pv_fcf + pv_term + net_cash) / shares, 2)

# Send notifications: new_triggers, active_buys, active_sells, all valuation alerts,
# and TECHNICAL ALERTS (50/200 DMA ±10% & 52W Range) 
def send_ntfy_alerts(live_prices, dcf_fundamentals=None, dma_data=None):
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

    new_triggers, active_buys, active_sells, dma_alerts = [], [], [], []
    state_changed = False

    for market, cur_sym in [("US", "$"), ("INDIA", "₹")]:
        buy_threshold = 25 if market == "US" else 20
        default_wacc = 9.5 if market == "US" else 10.5

        for stock in state.get(market, []):
            ticker = stock.get("ticker", "")
            old_price = float(stock.get("price") or 0)
            new_price = float(live_prices.get(market, {}).get(ticker) or old_price)

            dp = stock.setdefault("dcfParams", {})
            is_bank = bool((stock.get("magicParams") or {}).get("isBank"))
            live_dcf_in = (dcf_fundamentals or {}).get(market, {}).get(ticker, {})

            # Dynamically update DCF inputs unless manually locked in the UI modal
            if live_dcf_in and not dp.get("manualLock"):
                if live_dcf_in.get("baseFcf"):
                    dp["baseFcf"] = live_dcf_in["baseFcf"]
                    stock["fcf"] = f"${dp['baseFcf']}B" if market == "US" else f"₹{dp['baseFcf']:,.0f} Cr"
                if live_dcf_in.get("shares"):
                    dp["shares"] = live_dcf_in["shares"]
                if not is_bank and live_dcf_in.get("netCash") is not None:
                    dp["netCash"] = live_dcf_in["netCash"]
                if live_dcf_in.get("growth") is not None:
                    dp["growth"] = live_dcf_in["growth"]

                new_dcf = compute_dcf_per_share(dp)
                if new_dcf > 0 and new_dcf != float(stock.get("dcf") or 0):
                    stock["dcf"] = new_dcf
                    state_changed = True

            # Dynamically update YoY Growth, ROIC, and Magic Formula inputs
            if live_dcf_in:
                if live_dcf_in.get("revGrowth") is not None and live_dcf_in["revGrowth"] != stock.get("revGrowth"):
                    stock["revGrowth"] = live_dcf_in["revGrowth"]
                    state_changed = True
                if live_dcf_in.get("profGrowth") is not None and live_dcf_in["profGrowth"] != stock.get("profGrowth"):
                    stock["profGrowth"] = live_dcf_in["profGrowth"]
                    state_changed = True
                if live_dcf_in.get("roic") is not None and not dp.get("roicLock") and live_dcf_in["roic"] != stock.get("roic"):
                    stock["roic"] = live_dcf_in["roic"]
                    state_changed = True
                if not is_bank and live_dcf_in.get("magicParams") and not (stock.get("magicParams") or {}).get("manualLock"):
                    if live_dcf_in["magicParams"] != stock.get("magicParams"):
                        stock["magicParams"] = live_dcf_in["magicParams"]
                        state_changed = True

            dcf = float(stock.get("dcf") or 0)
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

            # Independent 50 & 200 DMA (+/- 10%) + 52-Week Low/High Technical Check
            dma_info = (dma_data or {}).get(market, {}).get(ticker)
            if dma_info and new_price > 0:
                dma50 = float(dma_info["dma50"])
                dma200 = float(dma_info["dma200"])
                high52 = float(dma_info.get("high52") or new_price)
                low52 = float(dma_info.get("low52") or new_price)

                pct_50 = ((new_price / dma50) - 1.0) * 100.0
                pct_200 = ((new_price / dma200) - 1.0) * 100.0
                from_low_pct = ((new_price / low52) - 1.0) * 100.0 if low52 > 0 else 0.0
                from_high_pct = ((new_price / high52) - 1.0) * 100.0 if high52 > 0 else 0.0
                range_note = f"52W Range: {cur_sym}{low52:,.2f} ({from_low_pct:+.1f}%) – {cur_sym}{high52:,.2f} ({from_high_pct:+.1f}%)"

                if new_price <= dma50 * 0.90 and new_price <= dma200 * 0.90:
                    tech_zone = "DMA_BELOW_10"
                elif new_price >= dma50 * 1.10 and new_price >= dma200 * 1.10:
                    tech_zone = "DMA_ABOVE_10"
                elif low52 > 0 and new_price <= low52 * 1.05:
                    tech_zone = "NEAR_52W_LOW"
                elif high52 > 0 and new_price >= high52 * 0.98:
                    tech_zone = "NEAR_52W_HIGH"
                else:
                    tech_zone = "NEUTRAL"

                prev_zone = stock.get("dmaAlertState", "NEUTRAL")
                if tech_zone != prev_zone:
                    stock["dmaAlertState"] = tech_zone
                    state_changed = True
                    if tech_zone == "DMA_BELOW_10":
                        dma_alerts.append(
                            f"• 📉 {ticker} ({market}): {cur_sym}{new_price:,.2f} is ≥10% BELOW both "
                            f"50DMA ({cur_sym}{dma50:,.2f}, {pct_50:+.1f}%) & 200DMA ({cur_sym}{dma200:,.2f}, {pct_200:+.1f}%) | {range_note}"
                        )
                    elif tech_zone == "DMA_ABOVE_10":
                        dma_alerts.append(
                            f"• 📈 {ticker} ({market}): {cur_sym}{new_price:,.2f} is ≥10% ABOVE both "
                            f"50DMA ({cur_sym}{dma50:,.2f}, {pct_50:+.1f}%) & 200DMA ({cur_sym}{dma200:,.2f}, {pct_200:+.1f}%) | {range_note}"
                        )
                    elif tech_zone == "NEAR_52W_LOW":
                        dma_alerts.append(
                            f"• 🔻 {ticker} ({market}): {cur_sym}{new_price:,.2f} is near 52W LOW | {range_note} "
                            f"(50DMA: {pct_50:+.1f}%, 200DMA: {pct_200:+.1f}%)"
                        )
                    elif tech_zone == "NEAR_52W_HIGH":
                        dma_alerts.append(
                            f"• 🔺 {ticker} ({market}): {cur_sym}{new_price:,.2f} is near/at 52W HIGH | {range_note} "
                            f"(50DMA: {pct_50:+.1f}%, 200DMA: {pct_200:+.1f}%)"
                        )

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
    if dma_alerts:
        lines.append("\n📊 TECHNICAL ALERTS (50/200 DMA ±10% & 52W Range):")
        lines.extend(dma_alerts)

    if lines:
        requests.post(
            ntfy_url,
            data="\n".join(lines).encode("utf-8"),
            headers={
                "Title": "Watchlist Buy / Sell & Technical Alerts",
                "Tags": "chart_with_upwards_trend",
                "Click": click_url
            },
            timeout=15
        )
        print("Sent ntfy push notification.")
    else:
        print("No BUY, SELL, or Technical alerts triggered.")
'''
def send_ntfy_alerts(live_prices, dcf_fundamentals=None):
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
            old_price = float(stock.get("price") or 0)
            new_price = float(live_prices.get(market, {}).get(ticker) or old_price)

            dp = stock.setdefault("dcfParams", {})
            is_bank = bool((stock.get("magicParams") or {}).get("isBank"))
            live_dcf_in = (dcf_fundamentals or {}).get(market, {}).get(ticker, {})

            # Dynamically update DCF inputs unless manually locked in the UI modal
            if live_dcf_in and not dp.get("manualLock"):
                if live_dcf_in.get("baseFcf"):
                    dp["baseFcf"] = live_dcf_in["baseFcf"]
                    stock["fcf"] = f"${dp['baseFcf']}B" if market == "US" else f"₹{dp['baseFcf']:,.0f} Cr"
                if live_dcf_in.get("shares"):
                    dp["shares"] = live_dcf_in["shares"]
                if not is_bank and live_dcf_in.get("netCash") is not None:
                    dp["netCash"] = live_dcf_in["netCash"]
                if live_dcf_in.get("growth") is not None:
                    dp["growth"] = live_dcf_in["growth"]

                new_dcf = compute_dcf_per_share(dp)
                if new_dcf > 0 and new_dcf != float(stock.get("dcf") or 0):
                    stock["dcf"] = new_dcf
                    state_changed = True

            # Dynamically update YoY Growth, ROIC, and Magic Formula inputs
            if live_dcf_in:
                if live_dcf_in.get("revGrowth") is not None and live_dcf_in["revGrowth"] != stock.get("revGrowth"):
                    stock["revGrowth"] = live_dcf_in["revGrowth"]
                    state_changed = True
                if live_dcf_in.get("profGrowth") is not None and live_dcf_in["profGrowth"] != stock.get("profGrowth"):
                    stock["profGrowth"] = live_dcf_in["profGrowth"]
                    state_changed = True
                if live_dcf_in.get("roic") is not None and not dp.get("roicLock") and live_dcf_in["roic"] != stock.get("roic"):
                    stock["roic"] = live_dcf_in["roic"]
                    state_changed = True
                if not is_bank and live_dcf_in.get("magicParams") and not (stock.get("magicParams") or {}).get("manualLock"):
                    if live_dcf_in["magicParams"] != stock.get("magicParams"):
                        stock["magicParams"] = live_dcf_in["magicParams"]
                        state_changed = True

            dcf = float(stock.get("dcf") or 0)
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
'''

_FX_CACHE = {}

def get_live_fx_and_cagr(from_cur, to_cur):
    """Returns (spot_fx_rate, annual_fx_cagr_decimal) dynamically from Yahoo Finance."""
    if not from_cur or not to_cur or from_cur == to_cur:
        return 1.0, 0.0
    pair = f"{from_cur}{to_cur}=X"
    if pair in _FX_CACHE:
        return _FX_CACHE[pair]
    try:
        hist = yf.Ticker(pair).history(period="3y")
        closes = hist["Close"].dropna()
        if len(closes) >= 2:
            spot = float(closes.iloc[-1])
            start = float(closes.iloc[0])
            years = max(1.0, (closes.index[-1] - closes.index[0]).days / 365.25)
            fx_cagr = ((spot / start) ** (1.0 / years)) - 1.0
            _FX_CACHE[pair] = (spot, fx_cagr)
            return spot, fx_cagr
    except Exception:
        pass
    return (86.0, 0.035) if (from_cur == "USD" and to_cur == "INR") else (1.0, 0.0)

# Generic code to fetch only NSE listed or BSE listed stock
def fetch_screener_india_fallback(ticker, yf_symbol=""):
    """Generic fallback for any NSE-only (.NS) or BSE-only (.BO) Indian stock missing on Yahoo Finance."""
    base = yf_symbol.split(".")[0].strip() if yf_symbol else ""
    ex_suffix = yf_symbol.split(".")[1].upper() if "." in yf_symbol else ""

    candidates = []
    if ex_suffix == "BO":
        for c in [base, ticker]:
            if c and c not in candidates:
                candidates.append(c)
    else:
        for c in [ticker, base]:
            if c and c not in candidates:
                candidates.append(c)

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9"
    }
    out = {}

    for slug in candidates:
        for report_type in ["consolidated", ""]:
            parts = ["https:/", "www.screener" + ".in", "company", slug]
            if report_type:
                parts.append(report_type)
            url = "/".join(parts) + "/"
            try:
                resp = requests.get(url, headers=headers, timeout=15)
                if resp.status_code != 200 or "Quarterly Results" not in resp.text:
                    continue
                html = resp.text

                m_price = re.search(r"Current Price.*?<span class=\"number\">([\d,\.]+)</span>", html, re.S)
                if m_price:
                    out["price"] = float(m_price.group(1).replace(",", ""))

                m_roce = re.search(r"ROCE.*?<span class=\"number\">([-\d\.]+)</span>", html, re.S)
                if m_roce:
                    out["roic"] = round(float(m_roce.group(1)), 1)

                q_sec = re.search(r"<section id=\"quarters\".*?</section>", html, re.S)
                if q_sec:
                    q_html = q_sec.group(0)
                    ths = [re.sub(r"<.*?>", "", h).strip() for h in re.findall(r"<th[^>]*>(.*?)</th>", q_html, re.S)]
                    q_dates = [h for h in ths if re.match(r"^[A-Z][a-z]{2}\s+\d{4}$", h)]

                    for label, key in [(r"Sales\s*\+?", "revGrowth"), (r"Net Profit\s*\+?", "profGrowth")]:
                        row_m = re.search(rf"<td[^>]*>\s*{label}\s*</td>(.*?)</tr>", q_html, re.S)
                        if row_m:
                            nums = [float(x.replace(",", "")) for x in re.findall(r"<td[^>]*>\s*([-\d,\.]+)\s*</td>", row_m.group(1))]
                            yoy = None
                            if len(q_dates) == len(nums) and len(q_dates) >= 2:
                                latest_m, latest_y = q_dates[-1].split()
                                target_header = f"{latest_m} {int(latest_y) - 1}"
                                if target_header in q_dates:
                                    prev_idx = q_dates.index(target_header)
                                    if nums[prev_idx] > 0:
                                        yoy = ((nums[-1] / nums[prev_idx]) - 1.0) * 100.0
                            if yoy is None and len(nums) >= 5 and nums[-5] > 0:
                                yoy = ((nums[-1] / nums[-5]) - 1.0) * 100.0
                            if yoy is not None:
                                out[key] = round(yoy, 2)

                if out.get("price") or out.get("revGrowth") is not None:
                    print(f"Screener fallback succeeded for {ticker} ({slug}/{report_type}): {out}")
                    return out
            except Exception as e:
                print(f"Screener attempt failed for {slug}/{report_type}: {e}")

    # Generic BSE India API fallback (price + quarterly results) for any numeric BSE scrip code (*.BO)
    if ex_suffix == "BO" and base.isdigit():
        try:
            bse_origin = "/".join(["https:/", "www.bseindia" + ".com"])
            bse_headers = {
                "User-Agent": headers["User-Agent"],
                "Referer": bse_origin + "/",
                "Origin": bse_origin,
                "Accept": "application/json, text/plain, */*"
            }
            # 1. Live BSE Stock Price
            q_url = "/".join(["https:/", "api.bseindia" + ".com", "BseIndiaAPI", "api", "GetStkHeaderData", "w"]) + f"?Ession_id=&scripcode={base}&flag=Equity"
            r = requests.get(q_url, headers=bse_headers, timeout=12)
            if r.status_code == 200:
                data = r.json()
                ltp = data.get("CurrRate") or data.get("LTP")
                if ltp:
                    out["price"] = float(str(ltp).replace(",", ""))

            # 2. BSE Official Quarterly Results Table (Consolidated first, then Standalone)
            for res_type in ["C", "S"]:
                res_url = "/".join(["https:/", "api.bseindia" + ".com", "BseIndiaAPI", "api", "TabResults_New", "w"]) + f"?scripcode={base}&tabtype={res_type}"
                rr = requests.get(res_url, headers=bse_headers, timeout=12)
                if rr.status_code == 200 and rr.text and "Table" in rr.text:
                    tbl = rr.json().get("Table") or []
                    for row in tbl:
                        desc = str(row.get("Description") or "").lower()
                        # BSE TabResults compares current quarter vs same quarter last year
                        cur_v = row.get("Col1") or row.get("CurQtr")
                        yoy_v = row.get("Col3") or row.get("PrevYrQtr")
                        if cur_v is not None and yoy_v is not None:
                            try:
                                c_num = float(str(cur_v).replace(",", ""))
                                y_num = float(str(yoy_v).replace(",", ""))
                                if y_num > 0:
                                    yoy_pct = round(((c_num / y_num) - 1.0) * 100.0, 2)
                                    if ("revenue from operations" in desc or "net sales" in desc or "total income" in desc) and "revGrowth" not in out:
                                        out["revGrowth"] = yoy_pct
                                    elif ("net profit" in desc or "profit for the period" in desc) and "profGrowth" not in out:
                                        out["profGrowth"] = yoy_pct
                            except ValueError:
                                pass
                    if "revGrowth" in out or "profGrowth" in out:
                        break

            if out:
                print(f"BSE API fallback succeeded for {ticker} ({base}): {out}")
        except Exception as e:
            print(f"BSE API fallback failed for {base}: {e}")

    return out

_SEC_CIK_MAP = None
def _get_sec_cik(ticker, headers):
    global _SEC_CIK_MAP
    if _SEC_CIK_MAP is None:
        try:
            r = requests.get("https://sec.gov", headers=headers, timeout=12)
            if r.status_code == 200:
                _SEC_CIK_MAP = {
                    v["ticker"].upper(): str(v["cik_str"]).zfill(10)
                    for v in r.json().values()
                }
            else:
                _SEC_CIK_MAP = {}
        except Exception:
            _SEC_CIK_MAP = {}
    return _SEC_CIK_MAP.get(ticker.upper().replace(".", "-"))


def fetch_us_ipo_fallback(ticker):
    """Fallback for newly listed US stocks (NASDAQ/NYSE) using fast_info + SEC EDGAR XBRL."""
    out = {}
    yf_sym = ticker.replace(".", "-")
    try:
        t = yf.Ticker(yf_sym)
        hist = t.history(period="5d")
        if not hist.empty:
            out["price"] = round(float(hist["Close"].dropna().iloc[-1]), 2)
    except Exception:
        pass

    # SEC EDGAR requires a descriptive User-Agent header
    sec_headers = {"User-Agent": "WatchlistTracker/1.0 (ramesingh@https://github.com)"}
    cik = _get_sec_cik(ticker, sec_headers)
    if not cik:
        return out

    try:
        url = f"https://sec.gov{cik}.json"
        r = requests.get(url, headers=sec_headers, timeout=15)
        if r.status_code != 200:
            return out
        facts = r.json().get("facts", {}).get("us-gaap", {})

        def latest_yoy_from_tag(tags):
            for tag in tags:
                units = facts.get(tag, {}).get("units", {}).get("USD", [])
                # Filter single-quarter (~90-day) 10-Q/10-K entries sorted newest -> oldest
                q_items = []
                for item in units:
                    if item.get("form") in ("10-Q", "10-K") and item.get("start") and item.get("end"):
                        # Keep quarterly durations (75-105 days)
                        from datetime import date
                        d1 = date.fromisoformat(item["start"])
                        d2 = date.fromisoformat(item["end"])
                        if 75 <= (d2 - d1).days <= 105:
                            q_items.append((item["end"], float(item["val"])))
                # Deduplicate by period end date, newest first
                dedup = {}
                for end_dt, val in sorted(q_items, key=lambda x: x[0], reverse=True):
                    if end_dt not in dedup:
                        dedup[end_dt] = val
                vals = list(dedup.values())
                if len(vals) >= 5 and vals[4] > 0:
                    return round(((vals[0] / vals[4]) - 1.0) * 100.0, 2)
            return None

        rev_g = latest_yoy_from_tag([
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "Revenues",
            "SalesRevenueNet"
        ])
        if rev_g is not None and -80.0 <= rev_g <= 300.0:
            out["revGrowth"] = rev_g

        prof_g = latest_yoy_from_tag(["NetIncomeLoss"])
        if prof_g is not None and -150.0 <= prof_g <= 300.0:
            out["profGrowth"] = prof_g

    except Exception as e:
        print(f"SEC EDGAR fallback skipped for {ticker}: {e}")

    return out

def fetch_dynamic_dcf_inputs(yf_symbol, market):
    expected_cur = "USD" if market == "US" else "INR"
    scale = 1e9 if market == "US" else 1e7  # $ Billions for US, ₹ Crores for India

    try:
        t = yf.Ticker(yf_symbol)
        info = t.info or {}
        fin_cur = info.get("financialCurrency") or info.get("currency") or expected_cur
        fx_spot, fx_cagr = 1.0, 0.0

        # 1. Diluted / Outstanding Shares (currency-independent)
        raw_shares = info.get("impliedSharesOutstanding") or info.get("sharesOutstanding")
        shares = round(float(raw_shares) / scale, 3) if raw_shares and float(raw_shares) > 0 else None

        # 2. Trailing Free Cash Flow (TTM) with Growth-CapEx Normalization
        ocf = info.get("operatingCashflow")
        raw_fcf = info.get("freeCashflow")
        cf = t.cashflow
        if cf is not None and not cf.empty:
            if not ocf and "Operating Cash Flow" in cf.index and not cf.loc["Operating Cash Flow"].dropna().empty:
                ocf = float(cf.loc["Operating Cash Flow"].dropna().iloc[0])
            if not raw_fcf:
                if "Free Cash Flow" in cf.index and not cf.loc["Free Cash Flow"].dropna().empty:
                    raw_fcf = float(cf.loc["Free Cash Flow"].dropna().iloc[0])
                elif ocf and "Capital Expenditure" in cf.index and not cf.loc["Capital Expenditure"].dropna().empty:
                    capex = abs(float(cf.loc["Capital Expenditure"].dropna().iloc[0]))
                    raw_fcf = float(ocf) - capex

        # Normalize heavy expansion capex for high-growth (>=20% annual rev CAGR) cash-generative companies
        rev_cagr = float(info.get("revenueGrowth") or 0)
        fin = t.financials
        if fin is not None and not fin.empty and "Total Revenue" in fin.index:
            rev_vals = [float(v) for v in fin.loc["Total Revenue"].dropna().tolist() if v is not None]
            if len(rev_vals) >= 2 and rev_vals[0] > 0 and rev_vals[-1] > 0:
                rev_cagr = ((rev_vals[0] / rev_vals[-1]) ** (1.0 / (len(rev_vals) - 1))) - 1.0

        if ocf and float(ocf) > 0 and rev_cagr >= 0.20:
            if not raw_fcf or float(raw_fcf) < (0.35 * float(ocf)):
                raw_fcf = 0.75 * float(ocf)

        base_fcf = round(float(raw_fcf) / scale, 2) if raw_fcf and float(raw_fcf) > 0 else None

        # 3. Full Treasury Net Cash (Cash + Short/Long-Term Investments - Total Debt)
        net_cash = None
        cash_val = float(info.get("totalCash") or 0)
        debt_val = float(info.get("totalDebt") or 0)
        lt_inv = 0.0
        bs = t.balance_sheet
        if bs is not None and not bs.empty:
            for k in ["Investments And Advances", "Investmentin Financial Assets", "Available For Sale Securities"]:
                if k in bs.index and not bs.loc[k].dropna().empty:
                    lt_inv = max(0.0, float(bs.loc[k].dropna().iloc[0]))
                    break
        if cash_val > 0 or debt_val > 0 or lt_inv > 0:
            net_cash = round(((cash_val + lt_inv) - debt_val) / scale, 2)

        # 4. Exact USD-reporting Indian ADR check (only INFY & WIT report in USD on Yahoo Finance;
        # never uses valuation ratios that could false-trigger on high-multiple stocks like ETERNAL)
        base_ticker = yf_symbol.split(".")[0].upper()
        usd_inr = 1.0
        is_usd_adr_mismatch = (
            market == "INDIA" and (fin_cur == "USD" or base_ticker in {"INFY", "WIT"})
        )
        if is_usd_adr_mismatch:
            usd_inr, usd_inr_cagr = get_live_fx_and_cagr("USD", "INR")
            if base_fcf is not None:
                base_fcf = round(base_fcf * usd_inr, 2)
            if net_cash is not None:
                net_cash = round(net_cash * usd_inr, 2)
            fx_cagr = usd_inr_cagr

        # 5. Multi-year Sales & Net Income CAGR (adjusted for FX if converted) + 20% haircut
        cagr_samples = []
        fin = t.financials
        if fin is not None and not fin.empty:
            for row_name in ["Total Revenue", "Net Income"]:
                if row_name in fin.index:
                    vals = [float(v) for v in fin.loc[row_name].dropna().tolist() if v is not None]
                    if len(vals) >= 2 and vals[0] > 0 and vals[-1] > 0:
                        n_years = len(vals) - 1
                        raw_cagr = ((vals[0] / vals[-1]) ** (1.0 / n_years)) - 1.0
                        adj_cagr = (((1.0 + raw_cagr) * (1.0 + fx_cagr)) - 1.0) * 100.0
                        if -20.0 <= adj_cagr <= 60.0:
                            cagr_samples.append(adj_cagr)

        haircut_growth = None
        if len(cagr_samples) >= 2:
            med_cagr = statistics.median(cagr_samples)
            haircut_growth = round(max(5.0, min(25.0, med_cagr * 0.80)), 1)

        # 6. TTM YoY Revenue & Profit Growth (%)
        rev_growth, prof_growth = None, None
        qfin = t.quarterly_financials

        # Helper to convert a USD quarterly value to INR using USDINR=X on that exact quarter date
        fx_hist = None
        if is_usd_adr_mismatch:
            try:
                fx_hist = yf.Ticker("USDINR=X").history(period="2y")["Close"].dropna()
            except Exception:
                fx_hist = None

        def to_native_qtr_val(val, col_date):
            if not is_usd_adr_mismatch:
                return float(val)
            if fx_hist is not None and not fx_hist.empty:
                try:
                    # Match nearest FX rate on or before the quarter end date
                    dt_str = str(col_date)[:10]
                    sub = fx_hist.loc[:dt_str]
                    rate = float(sub.iloc[-1]) if not sub.empty else usd_inr
                    return float(val) * rate
                except Exception:
                    pass
            return float(val) * usd_inr

        # Prefer exact YoY (Quarter 0 vs Quarter 4) from quarterly_financials
        if qfin is not None and not qfin.empty:
            if "Total Revenue" in qfin.index:
                s_rev = qfin.loc["Total Revenue"].dropna()
                if len(s_rev) >= 5 and float(s_rev.iloc[4]) > 0:
                    v0 = to_native_qtr_val(s_rev.iloc[0], s_rev.index[0])
                    v4 = to_native_qtr_val(s_rev.iloc[4], s_rev.index[4])
                    rg = ((v0 / v4) - 1.0) * 100.0
                    if -80.0 <= rg <= 250.0:
                        rev_growth = round(rg, 2)

            for net_key in ["Net Income", "Net Income Common Stockholders"]:
                if net_key in qfin.index:
                    s_net = qfin.loc[net_key].dropna()
                    if len(s_net) >= 5 and float(s_net.iloc[4]) > 0:
                        v0 = to_native_qtr_val(s_net.iloc[0], s_net.index[0])
                        v4 = to_native_qtr_val(s_net.iloc[4], s_net.index[4])
                        pg = ((v0 / v4) - 1.0) * 100.0
                        if -150.0 <= pg <= 300.0:
                            prof_growth = round(pg, 2)
                        break

        # Fallback to t.info only if quarterly_financials lacked 5 quarters
        if rev_growth is None and info.get("revenueGrowth") is not None:
            rg = float(info["revenueGrowth"]) * 100.0
            if is_usd_adr_mismatch and fx_cagr:
                rg = (((1.0 + rg / 100.0) * (1.0 + fx_cagr)) - 1.0) * 100.0
            if -80.0 <= rg <= 250.0:
                rev_growth = round(rg, 2)

        if prof_growth is None and info.get("earningsGrowth") is not None:
            pg = float(info["earningsGrowth"]) * 100.0
            if is_usd_adr_mismatch and fx_cagr:
                pg = (((1.0 + pg / 100.0) * (1.0 + fx_cagr)) - 1.0) * 100.0
            if -150.0 <= pg <= 300.0:
                prof_growth = round(pg, 2)
        
        # 7. ROIC & Magic Formula Inputs (EBIT, NWC, NFA) in native currency
        fx_mult = usd_inr if is_usd_adr_mismatch else 1.0
        ebit_raw = None
        tax_rate = 0.25
        if fin is not None and not fin.empty:
            for k in ["EBIT", "Operating Income"]:
                if k in fin.index and not fin.loc[k].dropna().empty:
                    ebit_raw = float(fin.loc[k].dropna().iloc[0])
                    break
            if "Tax Provision" in fin.index and "Pretax Income" in fin.index:
                pt = float(fin.loc["Pretax Income"].dropna().iloc[0])
                tp = float(fin.loc["Tax Provision"].dropna().iloc[0])
                if pt > 0 and tp >= 0:
                    tax_rate = max(0.15, min(0.35, tp / pt))

        nwc_raw, nfa_raw, inv_cap_raw = None, None, None
        if bs is not None and not bs.empty:
            ca = float(bs.loc["Current Assets"].dropna().iloc[0]) if "Current Assets" in bs.index and not bs.loc["Current Assets"].dropna().empty else None
            cl = float(bs.loc["Current Liabilities"].dropna().iloc[0]) if "Current Liabilities" in bs.index and not bs.loc["Current Liabilities"].dropna().empty else None
            if ca is not None and cl is not None:
                nwc_raw = max(0.0, ca - cl)

            for k in ["Net PPE", "Properties"]:
                if k in bs.index and not bs.loc[k].dropna().empty:
                    nfa_raw = max(0.0, float(bs.loc[k].dropna().iloc[0]))
                    break

            eq = float(bs.loc["Stockholders Equity"].dropna().iloc[0]) if "Stockholders Equity" in bs.index and not bs.loc["Stockholders Equity"].dropna().empty else None
            if eq is not None:
                inv_cap_raw = eq + debt_val - cash_val
            elif nwc_raw is not None and nfa_raw is not None:
                inv_cap_raw = nwc_raw + nfa_raw

        roic_val = None
        if ebit_raw is not None and inv_cap_raw and inv_cap_raw > 0:
            nopat = ebit_raw * (1.0 - tax_rate)
            roic_calc = (nopat / inv_cap_raw) * 100.0
            if -50.0 <= roic_calc <= 200.0:
                roic_val = round(roic_calc, 1)
        elif info.get("returnOnEquity") is not None:
            # Fallback ROE for banks/NBFCs where Invested Capital is N/A
            roe_calc = float(info["returnOnEquity"]) * 100.0
            if -50.0 <= roe_calc <= 100.0:
                roic_val = round(roe_calc, 1)

        if rev_growth is None or prof_growth is None:
            fb = fetch_us_ipo_fallback(base_ticker) if market == "US" else fetch_screener_india_fallback(base_ticker, yf_symbol)
            if rev_growth is None and fb.get("revGrowth") is not None:
                rev_growth = fb["revGrowth"]
            if prof_growth is None and fb.get("profGrowth") is not None:
                prof_growth = fb["profGrowth"]
            if roic_val is None and fb.get("roic") is not None:
                roic_val = fb["roic"]
        
        magic_out = None
        if ebit_raw is not None and nwc_raw is not None and nfa_raw is not None:
            magic_out = {
                "ebit": round((ebit_raw * fx_mult) / scale, 2),
                "nwc": round((nwc_raw * fx_mult) / scale, 2),
                "nfa": round((nfa_raw * fx_mult) / scale, 2)
            }

        return {
            "baseFcf": base_fcf,
            "netCash": net_cash,
            "shares": shares,
            "growth": haircut_growth,
            "revGrowth": rev_growth,
            "profGrowth": prof_growth,
            "roic": roic_val,
            "magicParams": magic_out
        }
        
    except Exception as e:
        print(f"DCF fundamentals fetch skipped for {yf_symbol}: {e}")
        return {}

if __name__ == "__main__":
    main()
