import json
import os
import datetime
import time
from zoneinfo import ZoneInfo
import re
import glob
import requests
import statistics
from bs4 import BeautifulSoup
import yfinance as yf
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
import io
import pandas as pd
import xml.etree.ElementTree as ET
from urllib.parse import urlunparse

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
                if len(yf_syms) == 1:
                    df = hist
                elif yf_sym in hist.columns.get_level_values(0):
                    df = hist[yf_sym]
                else:
                    df = hist.xs(yf_sym, axis=1, level=1)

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

    print(f"Computed 50/200 DMA & 52W range for {len(dma_map)}/{len(yf_syms)} tickers.")
    return dma_map

def get_active_watchlist_map():
    """Reads ONLY the active US & India stocks currently listed in your Secret Gist watchlist."""
    us_tickers = []
    india_map = {}  # {ticker: yf_symbol}

    token = os.environ.get("GIST_TOKEN", "").strip()
    gist_id = os.environ.get("GIST_ID", "").strip()
    gist_url = "/".join(["https:/", "api." + "github.com", "gists", gist_id])

    if token:
        try:
            res = requests.get(
                gist_url,
                headers={"Accept": "application/vnd.github+json", "Authorization": f"token {token}"},
                timeout=12
            )
            if res.status_code == 200:
                state = json.loads(res.json()["files"]["watchlist_state.json"]["content"])
                for s in state.get("US", []):
                    t = (s.get("ticker") or "").strip().upper()
                    if t and t not in us_tickers:
                        us_tickers.append(t)

                for s in state.get("INDIA", []):
                    t = (s.get("ticker") or "").strip().upper()
                    if not t:
                        continue
                    ex = (s.get("ex") or "").upper()
                    bse_match = re.search(r"BSE:\s*(\d+)", ex)
                    if s.get("yfSymbol"):
                        yf_sym = s["yfSymbol"].strip()
                    elif bse_match:
                        yf_sym = f"{bse_match.group(1)}.BO"
                    elif ex.startswith("BSE") and not ex.includes("NSE") if hasattr(ex, "includes") else ("BSE" in ex and "NSE" not in ex):
                        yf_sym = f"{t}.BO"
                    else:
                        yf_sym = DEFAULT_INDIA_TICKERS.get(t, f"{t}.NS")
                    india_map[t] = yf_sym

                if us_tickers or india_map:
                    return us_tickers, india_map
        except Exception as e:
            print(f"Gist active watchlist read warning (falling back to defaults): {e}")

    return list(DEFAULT_US_TICKERS), dict(DEFAULT_INDIA_TICKERS)

def _fetch_one_fundamental(market, ticker, yf_sym, us_prices, india_prices):
    if market == "US":
        data = fetch_dynamic_dcf_inputs(yf_sym, "US") if ticker in us_prices else {}
        if not data:
            fb = fetch_us_ipo_fallback(ticker)
            if fb.get("price") and ticker not in us_prices:
                us_prices[ticker] = fb["price"]
            return market, ticker, fb
        return market, ticker, data
    else:
        data = fetch_dynamic_dcf_inputs(yf_sym, "INDIA")
        needed = ("baseFcf", "netCash", "shares", "growth", "revGrowth", "profGrowth", "roic", "tangible", "ncav", "magicParams")
        if ticker not in india_prices or any(data.get(k) is None for k in needed) or not data.get("riskFlags"):
            fb = fetch_screener_india_fallback(ticker, yf_sym)
            if fb.get("price") and ticker not in india_prices:
                india_prices[ticker] = fb["price"]
            for k in needed:
                if data.get(k) is None and fb.get(k) is not None:
                    data[k] = fb[k]
            existing_flags = data.get("riskFlags") or []
            fb_flags = fb.get("riskFlags") or []
            data["riskFlags"] = list(dict.fromkeys(existing_flags + fb_flags))
        return market, ticker, data
        
def fetch_prices_and_technicals(ticker_map, chunk_size=150):
    """Chunked 1y batch download returning (prices_dict, dma_52w_dict) in one network call."""
    prices, dma_map = {}, {}
    if not ticker_map:
        return prices, dma_map

    items = [(t, t.replace(".", "-")) for t in ticker_map] if isinstance(ticker_map, list) else list(ticker_map.items())
    yf_to_ticker = {yf_sym: t for t, yf_sym in items}
    all_syms = list(yf_to_ticker.keys())

    for i in range(0, len(all_syms), chunk_size):
        chunk = all_syms[i:i + chunk_size]
        try:
            hist = yf.download(chunk, period="1y", interval="1d", group_by="ticker", progress=False, threads=True)
            if hist is None or hist.empty:
                continue

            for yf_sym in chunk:
                ticker = yf_to_ticker[yf_sym]
                try:
                    if not hasattr(hist.columns, "levels"):
                        df = hist
                    elif yf_sym in hist.columns.get_level_values(0):
                        df = hist[yf_sym]
                    else:
                        df = hist.xs(yf_sym, axis=1, level=1)

                    closes = df["Close"].dropna()
                    if not closes.empty:
                        prices[ticker] = round(float(closes.iloc[-1]), 2)
                    if len(closes) >= 200:
                        dma50 = round(float(closes.iloc[-50:].mean()), 2)
                        dma200 = round(float(closes.iloc[-200:].mean()), 2)
                        highs = df["High"].dropna() if "High" in df else closes
                        lows = df["Low"].dropna() if "Low" in df else closes
                        dma_map[ticker] = {
                            "dma50": dma50,
                            "dma200": dma200,
                            "high52": round(float(highs.iloc[-252:].max()), 2),
                            "low52": round(float(lows.iloc[-252:].min()), 2)
                        }
                except Exception:
                    continue
        except Exception as e:
            print(f"Batch chunk {i // chunk_size + 1} warning: {e}")

        if len(all_syms) > chunk_size:
            time.sleep(0.5)

    return prices, dma_map
    
def update_nse_symbol_catalog():
    """Fetches official active NSE equity list (EQUITY_L.csv) and writes nse_symbols.js for UI search autocomplete."""
    nse_csv_url = "/".join(["https:/", "nsearchives.nseindia" + ".com", "content", "equities", "EQUITY_L.csv"])
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept": "text/csv,*/*"
    }
    try:
        resp = requests.get(nse_csv_url, headers=headers, timeout=15)
        if resp.status_code == 200 and "SYMBOL" in resp.text[:200]:
            reader = csv.DictReader(io.StringIO(resp.text))
            symbols = []
            for row in reader:
                sym = (row.get("SYMBOL") or "").strip().upper()
                name = (row.get("NAME OF COMPANY") or "").strip()
                series = (row.get(" SERIES") or row.get("SERIES") or "").strip().upper()
                if sym and name and series in ("EQ", "BE"):
                    symbols.append([sym, name])
            if symbols:
                with open("nse_symbols.js", "w", encoding="utf-8") as f:
                    f.write("window.NSE_SYMBOL_DIRECTORY = " + json.dumps(symbols, separators=(",", ":")) + ";\n")
                print(f"Updated nse_symbols.js with {len(symbols)} active NSE equities.")
    except Exception as e:
        print(f"NSE symbol catalog update warning: {e}")

def fetch_india_10y_yield():
    """Fetches India '10-Year G-Sec Par Yield (FBIL)' (%) and change directly from RBI."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9"
    }
    rbi_urls = [
        "/".join(["https:/", "www.rbi.org" + ".in", "Scripts", "WSSViewDetail.aspx?TYPE=Section&PARAM1=4"]),
        "/".join(["https:/", "www.rbi.org" + ".in", "home.aspx"]),
        "/".join(["https:/", "www.rbi.org" + ".in"])
    ]
    for url in rbi_urls:
        try:
            res = requests.get(url, headers=headers, timeout=15)
            if res.status_code == 200 and "FBIL" in res.text:
                # Extract clean text rows around '10-Year G-Sec Par Yield (FBIL)'
                m_row = re.search(r"10-Year\s+G-Sec\s+Par\s+Yield\s*\(FBIL\)(.*?)(?:</tr>|\n)", res.text, re.I | re.S)
                if m_row:
                    row_txt = re.sub(r"<[^>]+>", " ", m_row.group(1))
                    nums = [float(x) for x in re.findall(r"\b([4-9]\.\d{2})\b", row_txt)]
                    if nums:
                        cur = round(nums[0], 2)
                        prev = round(nums[1], 2) if len(nums) >= 2 else cur
                        return {"price": cur, "change": round(cur - prev, 2)}
        except Exception:
            continue

    # Backup fallback if RBI portal is temporarily unreachable
    try:
        te_url = "/".join(["https:/", "tradingeconomics" + ".com", "india", "government-bond-yield"])
        res = requests.get(te_url, headers=headers, timeout=12)
        if res.status_code == 200:
            m = re.search(r"(?:India\s+10Y|10-Year|last\s+price)[^0-9]{0,80}([5-8]\.\d{2,3})", res.text, re.I | re.S)
            if m:
                return {"price": round(float(m.group(1)), 2), "change": 0.0}
    except Exception:
        pass
    return {}

# fetches both Indian and US indices in a single 5-day batch request
def fetch_market_indices():
    """Fetches latest level and daily change for Indian (SENSEX, NIFTY, IN10Y) and US (SP500, NASDAQ, US10Y, GOLD_OZ) indices."""
    out = {"INDIA": {}, "US": {}}
    targets = {
        ("INDIA", "SENSEX"): "^BSESN",
        ("INDIA", "NIFTY"): "^NSEI",
        ("US", "SP500"): "^GSPC",
        ("US", "NASDAQ"): "^IXIC",
        ("US", "US10Y"): "^TNX",
        ("US", "GOLD_OZ"): "GC=F",
    }
    try:
        hist = yf.download(list(targets.values()), period="5d", interval="1d", group_by="ticker", progress=False, threads=False)
        if hist is None or hist.empty:
            return out
        for (mkt, label), sym in targets.items():
            try:
                df = hist[sym] if hasattr(hist.columns, "levels") and sym in hist.columns.get_level_values(0) else hist
                closes = df["Close"].dropna()
                if len(closes) >= 2:
                    cur = round(float(closes.iloc[-1]), 2)
                    prev = round(float(closes.iloc[-2]), 2)
                    out[mkt][label] = {"price": cur, "change": round(cur - prev, 2)}
                elif len(closes) == 1:
                    out[mkt][label] = {"price": round(float(closes.iloc[-1]), 2), "change": 0.0}
            except Exception:
                continue
    except Exception as e:
        print(f"Market indices fetch warning: {e}")

    in10y = fetch_india_10y_yield()
    if in10y:
        out["INDIA"]["IN10Y"] = in10y
    return out

def get_usd_inr_rate():
    """Fetches the official FBIL / RBI USD-INR Reference Rate (e.g., 92.3659) with clean fallbacks."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9"
    }

    # 1. Official RBI Reference Rate Archive & Homepage Market Trends (FBIL USD/INR)
    rbi_urls = [
        "/".join(["https:/", "www.rbi.org" + ".in", "scripts", "ReferenceRateArchive.aspx"]),
        "/".join(["https:/", "www.rbi.org" + ".in", "Scripts", "WSSViewDetail.aspx?TYPE=Section&PARAM1=4"]),
        "/".join(["https:/", "www.rbi.org" + ".in", "home.aspx"])
    ]
    for url in rbi_urls:
        try:
            res = requests.get(url, headers=headers, timeout=15)
            if res.status_code == 200 and ("USD" in res.text or "Reference Rate" in res.text):
                # Match 4-decimal RBI/FBIL USD rate near date or USD label (e.g., 92.3659)
                m = re.search(r"(?:USD|US\s*Dollar|\d{2}[-/]\w{3}[-/]\d{4})[^0-9]{0,120}\b([7-9]\d\.\d{4})\b", res.text, re.I | re.S)
                if not m:
                    m = re.search(r"\b([8-9]\d\.\d{4})\b", res.text)
                if m:
                    rate = float(m.group(1))
                    if 75.0 <= rate <= 130.0:
                        return round(rate, 4)
        except Exception as e:
            print(f"RBI USD/INR scrape warning ({url}): {e}")

    # 2. Official FBIL Portal (fbil.org.in)
    try:
        fbil_url = "/".join(["https:/", "www.fbil.org" + ".in"])
        res = requests.get(fbil_url, headers=headers, timeout=12)
        if res.status_code == 200:
            m = re.search(r"USD[^0-9]{0,80}\b([7-9]\d\.\d{4})\b", res.text, re.I | re.S)
            if m:
                rate = float(m.group(1))
                if 75.0 <= rate <= 130.0:
                    return round(rate, 4)
    except Exception as e:
        print(f"FBIL USD/INR fetch warning: {e}")

    # 3. Fallback: Yahoo Finance USDINR=X (MultiIndex-safe)
    try:
        hist = yf.download("USDINR=X", period="5d", interval="1d", progress=False, threads=False)
        if hist is not None and not hist.empty and "Close" in hist:
            closes = hist["Close"].squeeze().dropna()
            if hasattr(closes, "iloc") and not closes.empty:
                rate = float(closes.iloc[-1])
                if 75.0 <= rate <= 130.0:
                    return round(rate, 4)
    except Exception:
        pass

    return 98.52

def fetch_inflation_rates():
    """Fetches latest YoY CPI Inflation (%) for US (Official BLS API + TE fallback) and India (TE)."""
    out = {"US": None, "INDIA": None}
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9"
    }

    # 1. US CPI YoY (%) — Official US Bureau of Labor Statistics (BLS) Public API (No API key needed)
    try:
        bls_url = "/".join(["https:/", "api.bls" + ".gov", "publicAPI", "v1", "timeseries", "data", "CUUR0000SA0"])
        res = requests.get(bls_url, headers=headers, timeout=15)
        if res.status_code == 200:
            series = res.json().get("Results", {}).get("series", [])
            data_pts = series[0].get("data", []) if series else []
            # Keep monthly rows (M01..M12), sorted newest -> oldest
            monthly = [d for d in data_pts if d.get("period", "").startswith("M") and d.get("period") != "M13"]
            if len(monthly) >= 13:
                cur_val = float(monthly[0]["value"])
                yr_ago_val = float(monthly[12]["value"])
                if yr_ago_val > 0:
                    yoy = ((cur_val / yr_ago_val) - 1.0) * 100.0
                    period_lbl = f"{monthly[0].get('periodName', '')} {monthly[0].get('year', '')}".strip()
                    out["US"] = {"rate": round(yoy, 2), "period": period_lbl or "Latest"}
    except Exception as e:
        print(f"US CPI BLS fetch warning: {e}")

    def _scrape_te_cpi(country_slug):
        try:
            url = "/".join(["https:/", "tradingeconomics" + ".com", country_slug, "inflation-cpi"])
            res = requests.get(url, headers=headers, timeout=15)
            if res.status_code == 200:
                # Check meta description first (most reliable across all countries)
                m = re.search(r'name="description"\s+content="[^"]*?Inflation\s+Rate[^"]*?(\d+\.\d{1,2})\s*percent', res.text, re.I)
                if not m:
                    m = re.search(r"Inflation\s+Rate[^0-9]{0,160}\b(\d+\.\d{1,2})\b", res.text, re.I | re.S)
                if not m:
                    m = re.search(r'id="p"[^>]*>(\d+\.\d{1,2})<', res.text)
                if m:
                    return {"rate": round(float(m.group(1)), 2), "period": "Latest"}
        except Exception as e:
            print(f"CPI fetch warning ({country_slug}): {e}")
        return None

    if out["US"] is None:
        out["US"] = _scrape_te_cpi("united-states")

    # 2. India CPI YoY (%)
    out["INDIA"] = _scrape_te_cpi("india")

    return out

def fetch_live_headlines(ticker, company_name, market="INDIA"):
    """Fetches recent news headlines dynamically from Yahoo Finance and Google News RSS."""
    headlines = []
    try:
        yf_sym = f"{ticker}.NS" if market == "INDIA" and not ticker.endswith((".NS", ".BO")) else ticker.replace(".", "-")
        news_items = yf.Ticker(yf_sym).news or []
        for item in news_items[:5]:
            title = item.get("title") or (item.get("content") or {}).get("title")
            if title:
                headlines.append(title.strip())
    except Exception:
        pass

    try:
        search_term = f"{company_name} {ticker} stock news" if company_name != ticker else f"{ticker} share news"
        q = requests.utils.quote(search_term)
        gl, ceid = ("IN", "IN:en") if market == "INDIA" else ("US", "US:en")
        rss_url = urlunparse((
            "https",
            ".".join(["news", "google", "com"]),
            "/rss/search",
            "",
            f"q={q}&hl=en-{gl}&gl={gl}&ceid={ceid}",
            ""
        ))
        resp = requests.get(rss_url, timeout=8, headers={"User-Agent": "Mozilla/5.0"})
        if resp.status_code == 200 and resp.text:
            root = ET.fromstring(resp.text)
            for item in root.findall(".//item")[:6]:
                t_el = item.find("title")
                if t_el is not None and t_el.text:
                    headlines.append(t_el.text.strip())
    except Exception:
        pass

    return list(dict.fromkeys(headlines))[:8]
    
'''
def fetch_live_headlines(ticker, company_name, market="INDIA"):
    """Fetches recent news headlines dynamically from Yahoo Finance and Google News RSS."""
    headlines = []
    try:
        yf_sym = f"{ticker}.NS" if market == "INDIA" and not ticker.endswith((".NS", ".BO")) else ticker.replace(".", "-")
        news_items = yf.Ticker(yf_sym).news or []
        for item in news_items[:5]:
            title = item.get("title") or (item.get("content") or {}).get("title")
            if title:
                headlines.append(title.strip())
    except Exception:
        pass

    try:
        q = requests.utils.quote(f'"{company_name}" stock (risk OR debt OR margin OR competition OR SEBI OR regulatory OR acquisition)')
        gl, ceid = ("IN", "IN:en") if market == "INDIA" else ("US", "US:en")
        rss_url = urlunparse((
            "https",
            ".".join(["news", "google", "com"]),
            "/rss/search",
            "",
            f"q={q}&hl=en-{gl}&gl={gl}&ceid={ceid}",
            ""
        ))
        resp = requests.get(rss_url, timeout=8, headers={"User-Agent": "Mozilla/5.0"})
        if resp.status_code == 200 and resp.text:
            root = ET.fromstring(resp.text)
            for item in root.findall(".//item")[:6]:
                t_el = item.find("title")
                if t_el is not None and t_el.text:
                    headlines.append(t_el.text.strip())
    except Exception:
        pass

    return list(dict.fromkeys(headlines))[:8]

def fetch_dynamic_risk_bullets(ticker, company_name, market, quant_flags, cached_entry=None):
    """Dynamically synthesizes 3-4 concise company-specific risk bullets from live news + financials."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    today_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")

    # Reuse cached summary if less than 7 days old and quant_flags haven't changed
    if cached_entry and cached_entry.get("autoRiskSummary") and cached_entry.get("autoRiskDate"):
        try:
            prev_dt = datetime.datetime.strptime(cached_entry["autoRiskDate"], "%Y-%m-%d")
            age_days = (datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - prev_dt).days
            if age_days < 7 and (cached_entry.get("riskFlags") or []) == (quant_flags or []):
                return cached_entry["autoRiskSummary"], cached_entry["autoRiskDate"]
        except Exception:
            pass

    headlines = fetch_live_headlines(ticker, company_name, market)
    if not api_key or (not headlines and not quant_flags):
        return (cached_entry or {}).get("autoRiskSummary", []), today_str

    prompt = (
        f"You are an equity research risk analyst. Based ONLY on the live headlines and financial signals below for "
        f"{company_name} ({ticker}, {market}), write 3 to 4 crisp, factual investment risk bullet points (max 18 words each). "
        f"Focus on concrete business, competitive, balance-sheet, cash-flow, or regulatory risks. "
        f"Return ONLY a JSON array of strings, no markdown.\n\n"
        f"Financial Red Flags: {json.dumps(quant_flags or [])}\n"
        f"Recent Headlines:\n" + "\n".join(f"- {h}" for h in headlines)
    )

    try:
        url = urlunparse((
            "https",
            ".".join(["generativelanguage", "googleapis", "com"]),
            "/v1beta/models/gemini-2.5-flash:generateContent",
            "",
            f"key={api_key}",
            ""
        ))
        payload = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.2}}
        r = requests.post(url, json=payload, timeout=15)
        if r.status_code == 200:
            raw_txt = r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
            raw_txt = re.sub(r"^```json\s*|\s*```$", "", raw_txt).strip()
            bullets = json.loads(raw_txt)
            if isinstance(bullets, list) and bullets:
                return [str(b).strip("•- ") for b in bullets[:4]], today_str
    except Exception as e:
        print(f"Dynamic risk summary warning for {ticker}: {e}")

    return (cached_entry or {}).get("autoRiskSummary", []), today_str
'''

def fetch_dynamic_risk_bullets(ticker, company_name, market, quant_flags, cached_entry=None):
    """Dynamically synthesizes 3-4 concise company-specific risk bullets from live news + financials."""
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    today_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")

    # Reuse cached summary if less than 7 days old and quant_flags haven't changed
    if cached_entry and cached_entry.get("autoRiskSummary") and cached_entry.get("autoRiskDate"):
        try:
            prev_dt = datetime.datetime.strptime(cached_entry["autoRiskDate"], "%Y-%m-%d")
            age_days = (datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - prev_dt).days
            if age_days < 7 and (cached_entry.get("riskFlags") or []) == (quant_flags or []):
                return cached_entry["autoRiskSummary"], cached_entry["autoRiskDate"]
        except Exception:
            pass

    if not api_key:
        return (cached_entry or {}).get("autoRiskSummary", []), today_str

    headlines = fetch_live_headlines(ticker, company_name, market)
    headlines_block = "\n".join(f"- {h}" for h in headlines) if headlines else "- No major breaking headlines returned; focus on core business, competitive, margin, balance-sheet, and regulatory risks."

    prompt = (
        f"You are an equity research risk analyst. For {company_name} ({ticker}, {market} market), "
        f"write 3 to 4 crisp, factual investment risk bullet points (max 18 words each) covering key business, "
        f"competitive, balance-sheet, cash-flow, commodity/margin, or regulatory risks. "
        f"Incorporate any relevant signals from the financial flags and recent headlines below. "
        f"Return ONLY a JSON array of strings, no markdown.\n\n"
        f"Financial Red Flags: {json.dumps(quant_flags or [])}\n"
        f"Recent Headlines:\n{headlines_block}"
    )

    try:
        url = urlunparse((
            "https",
            ".".join(["generativelanguage", "googleapis", "com"]),
            "/v1beta/models/gemini-3.5-flash-lite:generateContent",
            "",
            f"key={api_key}",
            ""
        ))
        payload = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.2}}
        r = requests.post(url, json=payload, timeout=15)
        if r.status_code == 200:
            raw_txt = r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
            raw_txt = re.sub(r"^```json\s*|\s*```$", "", raw_txt).strip()
            bullets = json.loads(raw_txt)
            if isinstance(bullets, list) and bullets:
                return [str(b).strip("•- ") for b in bullets[:4]], today_str
        else:
            print(f"Gemini API status {r.status_code} for {ticker}: {r.text[:180]}")
    except Exception as e:
        print(f"Dynamic risk summary warning for {ticker}: {e}")

    return (cached_entry or {}).get("autoRiskSummary", []), today_str

'''
def main():
    # 1. Load ONLY the active stocks currently listed in your watchlist (from Secret Gist, or defaults)
    active_us, active_india_map = get_active_watchlist_map()
    if not active_us and not active_india_map:
        us_syms, active_india_map = load_custom_tickers()
        active_us = ["BRK.B" if s == "BRK-B" else s for s in us_syms]

    target_ticker = os.environ.get("TARGET_TICKER", "").strip().upper()
    if target_ticker:
        active_us = [t for t in active_us if t == target_ticker]
        active_india_map = {t: sym for t, sym in active_india_map.items() if t == target_ticker}
        print(f"Targeted single-stock refresh for: {target_ticker}")
    else:
        print(f"Refreshing ONLY active watchlist stocks: {len(active_us)} US & {len(active_india_map)} India...")

    # 2. Fetch live prices + 50/200 DMA + 52-week high/low in one batch per market
    us_prices, us_dma = fetch_prices_and_technicals(active_us)
    india_prices, india_dma = fetch_prices_and_technicals(active_india_map)
    dma_data = {"US": us_dma, "INDIA": india_dma}

    # Retry .BO suffix if an .NS ticker missed in the initial batch
    missing_ns = {t: f"{t}.BO" for t, sym in active_india_map.items() if t not in india_prices and sym.endswith(".NS")}
    if missing_ns:
        bo_prices, bo_dma = fetch_prices_and_technicals(missing_ns)
        india_prices.update(bo_prices)
        india_dma.update(bo_dma)

    # 3. Fetch dynamic DCF, ROIC, Magic Formula & TTM growth in parallel for active stocks only
    print("Fetching dynamic DCF fundamentals in parallel...")
    dcf_fundamentals = {"US": {}, "INDIA": {}}

    tasks = [("US", t, t.replace(".", "-")) for t in active_us] + [
        ("INDIA", t, yf_sym) for t, yf_sym in active_india_map.items()
    ]
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [
            pool.submit(_fetch_one_fundamental, m, t, sym, us_prices, india_prices)
            for m, t, sym in tasks
        ]
        for fut in as_completed(futures):
            try:
                m, t, data = fut.result()
                if data:
                    dcf_fundamentals[m][t] = data
            except Exception as e:
                print(f"Parallel fundamental worker warning: {e}")

    if not target_ticker:
        update_nse_symbol_catalog()
    
    existing_payload = {}
    if target_ticker and os.path.exists("live_data.js"):
        try:
            with open("live_data.js", "r", encoding="utf-8") as f:
                raw_js = f.read()
            m_json = re.search(r"window\.LIVE_WATCHLIST_DATA\s*=\s*(\{.*\});", raw_js, re.S)
            if m_json:
                existing_payload = json.loads(m_json.group(1))
        except Exception as e:
            print(f"Existing live_data.js merge read warning: {e}")

    if target_ticker and existing_payload:
        final_us = existing_payload.get("us_prices", {})
        final_us.update(us_prices)
        final_in = existing_payload.get("india_prices", {})
        final_in.update(india_prices)
        final_dcf = existing_payload.get("dcfFundamentals", {"US": {}, "INDIA": {}})
        for m_key in ("US", "INDIA"):
            final_dcf.setdefault(m_key, {}).update(dcf_fundamentals.get(m_key, {}))
        gold_sessions = existing_payload.get("gold_sessions", [])
        final_indices = existing_payload.get("market_indices", {"INDIA": {}, "US": {}})
        final_inflation = existing_payload.get("inflation", {"US": None, "INDIA": None})
    else:
        update_nse_symbol_catalog()
        print("Fetching IBJA 24K Gold rates & US/India market indices...")
        gold_sessions = fetch_ibja_gold()
        final_indices = fetch_market_indices()
        final_inflation = fetch_inflation_rates()
        final_us, final_in, final_dcf = us_prices, india_prices, dcf_fundamentals

    usd_inr = get_usd_inr_rate()
    
    #ist_now = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=5, minutes=30)
    utc_now = datetime.datetime.now(datetime.timezone.utc)
    ist_str = utc_now.astimezone(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y, %I:%M %p IST")
    us_str = utc_now.astimezone(ZoneInfo("America/New_York")).strftime("%I:%M %p %Z")
    dual_timestamp = f"{ist_str} / {us_str}"

    payload = {
        "updated_at": dual_timestamp,
        "us_prices": final_us,
        "india_prices": final_in,
        "gold_sessions": gold_sessions,
        "market_indices": final_indices,
        "usd_inr": usd_inr,
        "inflation": final_inflation,
        "dcfFundamentals": final_dcf
    }

    with open("live_data.js", "w", encoding="utf-8") as f:
        f.write("window.LIVE_WATCHLIST_DATA = " + json.dumps(payload, indent=2) + ";\n")

    send_ntfy_alerts({"US": us_prices, "INDIA": india_prices}, dcf_fundamentals, dma_data)
    print(f"Done! Updated {len(us_prices)} US stocks and {len(india_prices)} India stocks.")
'''
def main():
    # 1. Load ONLY the active stocks currently listed in your watchlist (from Secret Gist, or defaults)
    active_us, active_india_map = get_active_watchlist_map()
    if not active_us and not active_india_map:
        us_syms, active_india_map = load_custom_tickers()
        active_us = ["BRK.B" if s == "BRK-B" else s for s in us_syms]

    target_ticker = os.environ.get("TARGET_TICKER", "").strip().upper()
    if target_ticker:
        active_us = [t for t in active_us if t == target_ticker]
        active_india_map = {t: sym for t, sym in active_india_map.items() if t == target_ticker}
        print(f"Targeted single-stock refresh for: {target_ticker}")
    else:
        print(f"Refreshing ONLY active watchlist stocks: {len(active_us)} US & {len(active_india_map)} India...")

    # 2. Fetch live prices + 50/200 DMA + 52-week high/low in one batch per market
    us_prices, us_dma = fetch_prices_and_technicals(active_us)
    india_prices, india_dma = fetch_prices_and_technicals(active_india_map)
    dma_data = {"US": us_dma, "INDIA": india_dma}

    # Retry .BO suffix if an .NS ticker missed in the initial batch
    missing_ns = {t: f"{t}.BO" for t, sym in active_india_map.items() if t not in india_prices and sym.endswith(".NS")}
    if missing_ns:
        bo_prices, bo_dma = fetch_prices_and_technicals(missing_ns)
        india_prices.update(bo_prices)
        india_dma.update(bo_dma)

    # 3. Fetch dynamic DCF, ROIC, Magic Formula & TTM growth in parallel for active stocks only
    print("Fetching dynamic DCF fundamentals in parallel...")
    dcf_fundamentals = {"US": {}, "INDIA": {}}

    tasks = [("US", t, t.replace(".", "-")) for t in active_us] + [
        ("INDIA", t, yf_sym) for t, yf_sym in active_india_map.items()
    ]
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [
            pool.submit(_fetch_one_fundamental, m, t, sym, us_prices, india_prices)
            for m, t, sym in tasks
        ]
        for fut in as_completed(futures):
            try:
                m, t, data = fut.result()
                if data:
                    dcf_fundamentals[m][t] = data
            except Exception as e:
                print(f"Parallel fundamental worker warning: {e}")

    # Load existing live_data.js so we can reuse 7-day cached AI risk summaries and merge single-ticker runs
    existing_payload = {}
    if os.path.exists("live_data.js"):
        try:
            with open("live_data.js", "r", encoding="utf-8") as f:
                raw_js = f.read()
            m_json = re.search(r"window\.LIVE_WATCHLIST_DATA\s*=\s*(\{.*\});", raw_js, re.S)
            if m_json:
                existing_payload = json.loads(m_json.group(1))
        except Exception as e:
            print(f"Existing live_data.js read warning: {e}")

    # 4. Synthesize live news-aware qualitative risk bullets (cached for 7 days unless quant flags change)
    print("Updating dynamic qualitative risk summaries...")
    for m_key in ("US", "INDIA"):
        for t_sym, d_obj in dcf_fundamentals.get(m_key, {}).items():
            prev_entry = ((existing_payload.get("dcfFundamentals") or {}).get(m_key) or {}).get(t_sym)
            c_name = d_obj.get("name") or t_sym
            bullets, r_date = fetch_dynamic_risk_bullets(t_sym, c_name, m_key, d_obj.get("riskFlags"), prev_entry)
            d_obj["autoRiskSummary"] = bullets
            d_obj["autoRiskDate"] = r_date

    if target_ticker and existing_payload:
        final_us = existing_payload.get("us_prices", {})
        final_us.update(us_prices)
        final_in = existing_payload.get("india_prices", {})
        final_in.update(india_prices)
        final_dcf = existing_payload.get("dcfFundamentals", {"US": {}, "INDIA": {}})
        for m_key in ("US", "INDIA"):
            final_dcf.setdefault(m_key, {}).update(dcf_fundamentals.get(m_key, {}))
        gold_sessions = existing_payload.get("gold_sessions", [])
        final_indices = existing_payload.get("market_indices", {"INDIA": {}, "US": {}})
        final_inflation = existing_payload.get("inflation", {"US": None, "INDIA": None})
    else:
        update_nse_symbol_catalog()
        print("Fetching IBJA 24K Gold rates & US/India market indices...")
        gold_sessions = fetch_ibja_gold()
        final_indices = fetch_market_indices()
        final_inflation = fetch_inflation_rates()
        final_us, final_in, final_dcf = us_prices, india_prices, dcf_fundamentals

    usd_inr = get_usd_inr_rate()

    utc_now = datetime.datetime.now(datetime.timezone.utc)
    ist_str = utc_now.astimezone(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y, %I:%M %p IST")
    us_str = utc_now.astimezone(ZoneInfo("America/New_York")).strftime("%I:%M %p %Z")
    dual_timestamp = f"{ist_str} / {us_str}"

    payload = {
        "updated_at": dual_timestamp,
        "us_prices": final_us,
        "india_prices": final_in,
        "gold_sessions": gold_sessions,
        "market_indices": final_indices,
        "usd_inr": usd_inr,
        "inflation": final_inflation,
        "dcfFundamentals": final_dcf
    }

    with open("live_data.js", "w", encoding="utf-8") as f:
        f.write("window.LIVE_WATCHLIST_DATA = " + json.dumps(payload, indent=2) + ";\n")

    send_ntfy_alerts({"US": us_prices, "INDIA": india_prices}, dcf_fundamentals, dma_data)
    print(f"Done! Updated {len(us_prices)} US stocks and {len(india_prices)} India stocks.")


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

    gist_id = os.environ.get("GIST_ID", "").strip()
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
    custom_alerts = []

    state_changed = False

    for market, cur_sym in [("US", "$"), ("INDIA", "₹")]:
        std_buy_threshold = 35 if market == "US" else 30
        comp_buy_threshold = 0 if market == "US" else -10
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
                dp.setdefault("years", 5)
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
                if live_dcf_in.get("tangible") and live_dcf_in["tangible"] != stock.get("tangible"):
                    stock["tangible"] = live_dcf_in["tangible"]
                    state_changed = True
                if live_dcf_in.get("ncav") and live_dcf_in["ncav"] != stock.get("ncav"):
                    stock["ncav"] = live_dcf_in["ncav"]
                    state_changed = True
                if live_dcf_in.get("divYield") is not None and live_dcf_in["divYield"] != stock.get("divYield"):
                    stock["divYield"] = live_dcf_in["divYield"]
                    state_changed = True
                if live_dcf_in.get("trailingPE") is not None and live_dcf_in["trailingPE"] != stock.get("trailingPE"):
                    stock["trailingPE"] = live_dcf_in["trailingPE"]
                    state_changed = True

                if not is_bank and live_dcf_in.get("magicParams") and not (stock.get("magicParams") or {}).get("manualLock"):
                    if live_dcf_in["magicParams"] != stock.get("magicParams"):
                        stock["magicParams"] = live_dcf_in["magicParams"]
                        state_changed = True

            if new_price > 0 and new_price != old_price:
                stock["price"] = new_price
                state_changed = True
                
            dcf = float(stock.get("dcf") or 0)
            if new_price <= 0 or dcf <= 0:
                continue

            # Custom user-defined price & P/E alerts (stored in Secret Gist via private mode)
            ca = stock.get("customAlerts") or {}
            if new_price > 0 and isinstance(ca, dict):
                below_on = bool(ca.get("belowEnabled"))
                below_x = float(ca.get("belowPrice") or 0)
                if below_on and below_x > 0 and new_price < below_x:
                    custom_alerts.append(
                        f"• {ticker} ({market}): Price {cur_sym}{new_price:,.2f} fell BELOW {cur_sym}{below_x:,.2f}"
                    )

                above_on = bool(ca.get("aboveEnabled"))
                above_x = float(ca.get("abovePrice") or 0)
                if above_on and above_x > 0 and new_price > above_x:
                    custom_alerts.append(
                        f"• {ticker} ({market}): Price {cur_sym}{new_price:,.2f} went ABOVE {cur_sym}{above_x:,.2f}"
                    )

            cur_pe = float((live_dcf_in or {}).get("trailingPE") or stock.get("trailingPE") or 0)
            if cur_pe > 0 and isinstance(ca, dict):
                pe_below_on = bool(ca.get("peBelowEnabled"))
                pe_below_x = float(ca.get("peBelowVal") or 0)
                if pe_below_on and pe_below_x > 0 and cur_pe < pe_below_x:
                    custom_alerts.append(
                        f"• {ticker} ({market}): P/E {cur_pe:.1f}× fell BELOW {pe_below_x:.1f}×"
                    )

                pe_above_on = bool(ca.get("peAboveEnabled"))
                pe_above_x = float(ca.get("peAboveVal") or 0)
                if pe_above_on and pe_above_x > 0 and cur_pe > pe_above_x:
                    custom_alerts.append(
                        f"• {ticker} ({market}): P/E {cur_pe:.1f}× went ABOVE {pe_above_x:.1f}×"
                    )
            
            wacc = float((stock.get("dcfParams") or {}).get("wacc") or default_wacc)
            is_bank = bool((stock.get("magicParams") or {}).get("isBank"))
            roic = stock.get("roic")
            roic_val = float(roic) if roic is not None else None
            #prof_growth = float(stock.get("profGrowth") or 0)

            #is_compounder = (not is_bank) and (roic_val is not None) and (roic_val >= 20) and (prof_growth > 0)
            rev_growth = float(stock.get("revGrowth") or 0)
            prof_growth = float(stock.get("profGrowth") or 0)

            #is_compounder = (not is_bank) and (roic_val is not None) and (roic_val >= 20) and (prof_growth > 0 or rev_growth >= 15)
            #sell_threshold = -50 if is_compounder else -20
            #roic_breach = (not is_bank) and (roic_val is not None) and (roic_val < (wacc - 2.0))
            is_compounder = (not is_bank) and (roic_val is not None) and (roic_val >= 20) and (prof_growth > 0 or rev_growth >= 15)
            buy_threshold = comp_buy_threshold if is_compounder else std_buy_threshold
            sell_threshold = -100 if is_compounder else -50
            roic_breach = (not is_bank) and (roic_val is not None) and (roic_val < (wacc - 3.0)) and (prof_growth < 0)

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

                shift_tag = "🆕 " if tech_zone != prev_zone else ""
                if tech_zone == "DMA_BELOW_10":
                    dma_alerts.append(
                        f"• {shift_tag}📉 {ticker} ({market}): {cur_sym}{new_price:,.2f} is ≥10% BELOW both "
                        f"50DMA ({cur_sym}{dma50:,.2f}, {pct_50:+.1f}%) & 200DMA ({cur_sym}{dma200:,.2f}, {pct_200:+.1f}%) | {range_note}"
                    )
                elif tech_zone == "DMA_ABOVE_10":
                    dma_alerts.append(
                        f"• {shift_tag}📈 {ticker} ({market}): {cur_sym}{new_price:,.2f} is ≥10% ABOVE both "
                        f"50DMA ({cur_sym}{dma50:,.2f}, {pct_50:+.1f}%) & 200DMA ({cur_sym}{dma200:,.2f}, {pct_200:+.1f}%) | {range_note}"
                    )
                elif tech_zone == "NEAR_52W_LOW":
                    dma_alerts.append(
                        f"• {shift_tag}🔻 {ticker} ({market}): {cur_sym}{new_price:,.2f} is near 52W LOW | {range_note} "
                        f"(50DMA: {pct_50:+.1f}%, 200DMA: {pct_200:+.1f}%)"
                    )
                elif tech_zone == "NEAR_52W_HIGH":
                    dma_alerts.append(
                        f"• {shift_tag}🔺 {ticker} ({market}): {cur_sym}{new_price:,.2f} is near/at 52W HIGH | {range_note} "
                        f"(50DMA: {pct_50:+.1f}%, 200DMA: {pct_200:+.1f}%)"
                    )

            if new_price != old_price:
                stock["price"] = new_price
                state_changed = True

    from zoneinfo import ZoneInfo
    utc_now = datetime.datetime.now(datetime.timezone.utc)
    ist_str = utc_now.astimezone(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y, %I:%M %p IST")
    us_str = utc_now.astimezone(ZoneInfo("America/New_York")).strftime("%I:%M %p %Z")
    state["updated_at"] = f"{ist_str} / {us_str}"

    try:
        requests.patch(
            gist_url,
            headers=headers,
            json={"files": {"watchlist_state.json": {"content": json.dumps(state, indent=2)}}},
            timeout=15
        )
    except Exception as e:
        print(f"Gist sync patch warning: {e}")

    if os.environ.get("TARGET_TICKER", "").strip():
        print("Single-stock Gist patch complete (skipping full ntfy alert).")
        return

    lines = []
    if custom_alerts:
        lines.append("\n🎯 CUSTOM PRICE & P/E ALERTS:")
        lines.extend(custom_alerts)
    if new_triggers:
        lines.append("🔔 NEW SIGNAL SHIFTS:")
        lines.extend(new_triggers)
    if active_buys:
        lines.append("\n🟢 UNDERVALUED ZONE (Meets MOS Threshold):")
        lines.extend([f"• {b}" for b in active_buys])
    if active_sells:
        lines.append("\n🔴 OVERVALUED ZONE (Exceeds Upper Valuation Band / Decay):")
        lines.extend([f"• {s}" for s in active_sells])
    if dma_alerts:
        lines.append("\n📊 TECHNICAL ALERTS (50/200 DMA ±10% & 52W Range):")
        lines.extend(dma_alerts)

    if lines:
        lines.append(f"\n🔗 [Open Watchlist]({click_url})")
        requests.post(
            ntfy_url,
            data="\n".join(lines).encode("utf-8"),
            headers={
                "Title": "Watchlist Buy / Sell & Technical Alerts",
                "Tags": "chart_with_upwards_trend",
                "Markdown": "yes",
                "Actions": f"view, Open Watchlist, {click_url}, clear=true"
            },
            timeout=15
        )
        print("Sent ntfy push notification.")
    else:
        print("No BUY, SELL, or Technical alerts triggered.")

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

def _extract_section_row_nums(html, section_id, row_keywords):
    sec = re.search(rf'<section id="{section_id}".*?</section>', html, re.S)
    if not sec:
        return []
    for tr_html in re.findall(r"<tr[^>]*>(.*?)</tr>", sec.group(0), re.S):
        tds = re.findall(r"<td[^>]*>(.*?)</td>", tr_html, re.S)
        if len(tds) < 2:
            continue
        label = re.sub(r"<.*?>", "", tds[0]).replace("&nbsp;", " ").replace("+", "").strip().lower()
        if any(kw in label for kw in row_keywords):
            nums = []
            for cell in tds[1:]:
                txt = re.sub(r"<.*?>", "", cell).replace(",", "").replace("%", "").strip()
                try:
                    nums.append(float(txt))
                except ValueError:
                    pass
            if nums:
                return nums
    return []

def parse_html_financial_red_flags(html, is_bank=False):
    if is_bank or not html:
        return []
    flags = []
    try:
        # 1. Quarterly Operating Profit Margin (OPM %) Compression
        opm_vals = _extract_section_row_nums(html, "quarters", ("opm %", "opm"))
        if len(opm_vals) >= 2:
            prev_opm, curr_opm = opm_vals[-2], opm_vals[-1]
            if (prev_opm - curr_opm) >= 2.5:
                flags.append(f"QoQ OPM Compression: {prev_opm:.0f}% → {curr_opm:.0f}% (-{prev_opm - curr_opm:.0f} pp)")

        # 2. Borrowings / Debt Surge (Balance Sheet — ignores low-leverage lease liabilities where Debt/Equity < 0.25x)
        debt_vals = _extract_section_row_nums(html, "balance-sheet", ("borrowings", "total debt"))
        eq_cap_vals = _extract_section_row_nums(html, "balance-sheet", ("equity capital",))
        res_vals = _extract_section_row_nums(html, "balance-sheet", ("reserves",))
        curr_equity = ((eq_cap_vals[-1] if eq_cap_vals else 0.0) + (res_vals[-1] if res_vals else 0.0))

        if len(debt_vals) >= 2:
            prev_debt, curr_debt = debt_vals[-2], debt_vals[-1]
            de_ratio = (curr_debt / curr_equity) if curr_equity > 0 else 1.0
            if de_ratio >= 0.25:
                if prev_debt > 0 and curr_debt > (prev_debt * 1.30):
                    jump_pct = ((curr_debt / prev_debt) - 1.0) * 100.0
                    flags.append(f"Borrowings Surge: ₹{prev_debt:,.0f} Cr → ₹{curr_debt:,.0f} Cr (+{jump_pct:.0f}%)")
                elif prev_debt <= 10 and curr_debt >= 50:
                    flags.append(f"New Debt Added: Borrowings jumped from ₹{prev_debt:,.0f} Cr to ₹{curr_debt:,.0f} Cr")

        # 3. Operating Cash Flow vs. Net Profit Divergence (Working capital / receivable stretch)
        ocf_vals = _extract_section_row_nums(html, "cash-flow", ("cash from operating activity", "operating activity"))
        pat_vals = _extract_section_row_nums(html, "profit-loss", ("net profit",))
        if ocf_vals and pat_vals:
            curr_ocf = ocf_vals[-1]
            curr_pat = pat_vals[-2] if len(pat_vals) >= 2 else pat_vals[-1]
            if curr_ocf < 0:
                flags.append(f"Negative Operating Cash Flow: ₹{curr_ocf:,.0f} Cr")
            elif curr_pat > 0 and (curr_ocf / curr_pat) < 0.65:
                conv_pct = (curr_ocf / curr_pat) * 100.0
                flags.append(f"Weak Cash Conversion: OCF is only {conv_pct:.0f}% of Net Profit (working capital stretch)")
    except Exception as e:
        print(f"HTML red flag parser warning: {e}")
    return flags

# Generic code to fetch only NSE listed or BSE listed stock
def fetch_screener_india_fallback(ticker, yf_symbol=""):
    """Multi-source fallback for BSE-only (.BO) or NSE-only (.NS) stocks missing on Yahoo Finance."""
    base = yf_symbol.split(".")[0].strip() if yf_symbol else ""
    ex_suffix = yf_symbol.split(".")[1].upper() if "." in yf_symbol else ""

    candidates = [base, ticker] if ex_suffix == "BO" else [ticker, base]
    candidates = [c for c in dict.fromkeys(candidates) if c]

    browser_ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    out = {}

    # Source 1: BSE India Official API with warm Session cookies (for numeric BSE scrip codes like 544937.BO)
    if ex_suffix == "BO" and base.isdigit():
        try:
            sess = requests.Session()
            bse_home = "/".join(["https:/", "www.bseindia" + ".com", ""])
            sess.headers.update({
                "User-Agent": browser_ua,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9"
            })
            # Warm up session cookies on BSE homepage
            sess.get(bse_home, timeout=10)

            api_headers = {
                "User-Agent": browser_ua,
                "Referer": bse_home,
                "Origin": bse_home.rstrip("/"),
                "Accept": "application/json, text/plain, */*"
            }
            # Live BSE Price
            q_url = "/".join(["https:/", "api.bseindia" + ".com", "BseIndiaAPI", "api", "GetStkHeaderData", "w"]) + f"?Ession_id=&scripcode={base}&flag=Equity"
            r = sess.get(q_url, headers=api_headers, timeout=12)
            if r.status_code == 200 and r.text:
                data = r.json()
                ltp = data.get("CurrRate") or data.get("LTP")
                if ltp and float(str(ltp).replace(",", "")) > 0:
                    out["price"] = float(str(ltp).replace(",", ""))

            # Official BSE Quarterly Financial Results (Consolidated 'C', then Standalone 'S')
            for res_type in ["C", "S"]:
                res_url = "/".join(["https:/", "api.bseindia" + ".com", "BseIndiaAPI", "api", "TabResults_New", "w"]) + f"?scripcode={base}&tabtype={res_type}"
                rr = sess.get(res_url, headers=api_headers, timeout=12)
                if rr.status_code == 200 and rr.text and "Table" in rr.text:
                    tbl = rr.json().get("Table") or []
                    for row in tbl:
                        desc = str(row.get("Description") or "").lower()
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
        except Exception as e:
            print(f"BSE session API check for {base}: {e}")

    # Source 2: Screener.in (Consolidated -> Standalone)
    # if not out.get("price") or out.get("revGrowth") is None:
    if not out.get("price") or out.get("revGrowth") is None or "riskFlags" not in out:
        sc_headers = {"User-Agent": browser_ua, "Accept": "text/html,application/xhtml+xml"}
        for slug in candidates:
            for report_type in ["consolidated", ""]:
                parts = ["https:/", "www.screener" + ".in", "company", slug]
                if report_type:
                    parts.append(report_type)
                url = "/".join(parts) + "/"
                try:
                    resp = requests.get(url, headers=sc_headers, timeout=12)
                    if resp.status_code != 200 or "Quarterly Results" not in resp.text:
                        continue
                    html = resp.text

                    if not out.get("price"):
                        m_price = re.search(r"Current Price.*?<span class=\"number\">([\d,\.]+)</span>", html, re.S)
                        if m_price:
                            out["price"] = float(m_price.group(1).replace(",", ""))

                    if out.get("roic") is None:
                        m_roce = re.search(r"ROCE.*?<span class=\"number\">([-\d\.]+)</span>", html, re.S)
                        if m_roce:
                            out["roic"] = round(float(m_roce.group(1)), 1)

                    q_sec = re.search(r"<section id=\"quarters\".*?</section>", html, re.S)
                    if q_sec:
                        q_html = q_sec.group(0)
                        ths = [re.sub(r"<.*?>", "", h).strip() for h in re.findall(r"<th[^>]*>(.*?)</th>", q_html, re.S)]
                        q_dates = [h for h in ths if re.match(r"^[A-Z][a-z]{2}\s+\d{4}$", h)]

                        # Parse every <tr> row by stripping HTML tags from its first <td> label
                        for tr_html in re.findall(r"<tr[^>]*>(.*?)</tr>", q_html, re.S):
                            tds = re.findall(r"<td[^>]*>(.*?)</td>", tr_html, re.S)
                            if len(tds) < 2:
                                continue
                            row_label = re.sub(r"<.*?>", "", tds[0]).replace("&nbsp;", " ").strip().lower()
                            key = None
                            if row_label.startswith("sales") or row_label.startswith("revenue"):
                                key = "revGrowth"
                            elif row_label.startswith("net profit"):
                                key = "profGrowth"
                            if not key or key in out:
                                continue

                            nums = []
                            for cell in tds[1:]:
                                txt = re.sub(r"<.*?>", "", cell).replace(",", "").strip()
                                try:
                                    nums.append(float(txt))
                                except ValueError:
                                    pass

                            yoy = None
                            # 1. True 8-quarter rolling TTM YoY: Sum(last 4 qtrs) vs Sum(prior 4 qtrs)
                            if len(nums) >= 8 and sum(nums[-8:-4]) > 0:
                                yoy = ((sum(nums[-4:]) / sum(nums[-8:-4])) - 1.0) * 100.0
                            # 2. Exact calendar-month YoY from table headers (e.g. Sep 2026 vs Sep 2025)
                            elif len(q_dates) == len(nums) and len(q_dates) >= 2:
                                latest_m, latest_y = q_dates[-1].split()
                                target_header = f"{latest_m} {int(latest_y) - 1}"
                                if target_header in q_dates:
                                    prev_idx = q_dates.index(target_header)
                                    if nums[prev_idx] > 0:
                                        yoy = ((nums[-1] / nums[prev_idx]) - 1.0) * 100.0
                            # 3. Standard 4-quarter lag fallback (for 5-7 quarter listings like NSE)
                            elif len(nums) >= 5 and nums[-5] > 0:
                                yoy = ((nums[-1] / nums[-5]) - 1.0) * 100.0

                            if yoy is not None:
                                out[key] = round(yoy, 2)

                    # Fallback to Screener's 'Compounded Sales/Profit Growth' TTM row if Quarterly table had < 5 quarters
                    if out.get("revGrowth") is None or out.get("profGrowth") is None:
                        for tbl_title, key in [("Compounded Sales Growth", "revGrowth"), ("Compounded Profit Growth", "profGrowth")]:
                            if key in out:
                                continue
                            m_ttm = re.search(rf"{tbl_title}.*?<td>\s*TTM:\s*</td>\s*<td>\s*([-\d\.]+)%", html, re.S)
                            if m_ttm:
                                out[key] = round(float(m_ttm.group(1)), 2)
                        
                    is_bank_sector = any(w in html.lower() for w in ("sector/bank", "sector/finance", "nbfc"))
                    out["riskFlags"] = parse_html_financial_red_flags(html, is_bank=is_bank_sector)
                    #if out.get("price") and out.get("revGrowth") is not None:
                    if out.get("price") and out.get("revGrowth") is not None and "riskFlags" in out:
                        break
                except Exception:
                    continue

    # Source 3: Google Finance HTML quote fallback (e.g. BOM:544937 or NSE:TICKER)
    if not out.get("price"):
        gf_sym = f"BOM:{base}" if (ex_suffix == "BO" and base.isdigit()) else f"NSE:{ticker}"
        try:
            gf_url = "/".join(["https:/", "www.google" + ".com", "finance", "quote", gf_sym])
            gr = requests.get(gf_url, headers={"User-Agent": browser_ua}, timeout=10)
            if gr.status_code == 200:
                m_gf = re.search(r'data-last-price="([\d\.]+)"', gr.text)
                if m_gf and float(m_gf.group(1)) > 0:
                    out["price"] = round(float(m_gf.group(1)), 2)
        except Exception:
            pass

    print(f"Fallback result for {ticker} ({yf_symbol}): {out}")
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

def _is_valid_num(v):
    try:
        return v is not None and not math.isnan(float(v))
    except Exception:
        return False

def _first_valid_row(df, keys, col_idx=0):
    if df is None or df.empty or df.shape[1] <= col_idx:
        return None
    for k in keys:
        if k in df.index and _is_valid_num(df.loc[k].iloc[col_idx]):
            return float(df.loc[k].iloc[col_idx])
    return None

def compute_auto_risk_flags(ticker_obj, is_bank=False, base_fcf=None):
    """Detects early-warning quantitative red flags from cash flow, balance sheet, and quarterly margins."""
    if is_bank:
        return []
    flags = []

    try:
        info = ticker_obj.info or {}
        cf = ticker_obj.cashflow
        inc = ticker_obj.income_stmt
        bs = ticker_obj.balance_sheet

        # 1. Profit-to-Cash Divergence & Negative FCF (Working capital / receivable stretch)
        ocf = _first_valid_row(cf, (
            "Operating Cash Flow",
            "Cash Flow From Continuing Operating Activities",
            "Total Cash From Operating Activities"
        ), 0)
        if ocf is None and _is_valid_num(info.get("operatingCashflow")):
            ocf = float(info["operatingCashflow"])

        net_inc = _first_valid_row(inc, (
            "Net Income",
            "Net Income Common Stockholders",
            "Net Income From Continuing Operation Net Minority Interest",
            "Net Income Continuous Operations"
        ), 0)
        if net_inc is None and _is_valid_num(info.get("netIncomeToCommon")):
            net_inc = float(info["netIncomeToCommon"])

        if base_fcf is not None and base_fcf < 0:
            flags.append("Negative Free Cash Flow (FCF < 0)")
        elif ocf is not None and net_inc is not None and net_inc > 0:
            if ocf < 0:
                flags.append("Negative Operating Cash Flow despite positive accounting profit")
            elif (ocf / net_inc) < 0.70:
                flags.append(f"Weak Cash Conversion: OCF is only {(ocf / net_inc) * 100:.0f}% of Net Profit (working capital stretch)")

        # 2. High Debt Load or YoY Debt Surge (Debt-funded acquisitions / capex strain)
        tot_debt = _first_valid_row(bs, ("Total Debt", "Long Term Debt And Capital Lease Obligation", "Long Term Debt"), 0)
        prev_debt = _first_valid_row(bs, ("Total Debt", "Long Term Debt And Capital Lease Obligation", "Long Term Debt"), 1)
        equity = _first_valid_row(bs, ("Stockholders Equity", "Total Equity Gross Minority Interest", "Common Stock Equity"), 0)

        de_ratio = None
        if tot_debt is not None and equity is not None and equity > 0:
            de_ratio = tot_debt / equity
        elif _is_valid_num(info.get("debtToEquity")):
            de_ratio = float(info["debtToEquity"]) / 100.0

        if de_ratio is not None and de_ratio > 0.80:
            flags.append(f"Elevated Leverage: Debt/Equity at {de_ratio:.2f}x")
        if tot_debt is not None and prev_debt is not None and prev_debt > 0 and tot_debt > (prev_debt * 1.30):
            pct_jump = ((tot_debt / prev_debt) - 1.0) * 100.0
            flags.append(f"Debt Surge: Total Debt jumped +{pct_jump:.0f}% YoY")

        # 3. Operating Margin Compression (Latest quarter vs prior quarter or YoY quarter)
        q_inc = ticker_obj.quarterly_income_stmt
        if q_inc is not None and not q_inc.empty and q_inc.shape[1] >= 2:
            r0 = _first_valid_row(q_inc, ("Total Revenue", "Operating Revenue"), 0)
            r1 = _first_valid_row(q_inc, ("Total Revenue", "Operating Revenue"), 1)
            o0 = _first_valid_row(q_inc, ("Operating Income", "EBIT"), 0)
            o1 = _first_valid_row(q_inc, ("Operating Income", "EBIT"), 1)
            if r0 and r1 and o0 is not None and o1 is not None and r0 > 0 and r1 > 0:
                m0 = (o0 / r0) * 100.0
                m1 = (o1 / r1) * 100.0
                if (m1 - m0) >= 2.0:
                    flags.append(f"QoQ Operating Margin Compression: {m1:.1f}% → {m0:.1f}% (-{m1 - m0:.1f} pp)")
    except Exception as e:
        print(f"Auto risk flag warning: {e}")

    return flags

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

        raw_dy = info.get("dividendYield")
        div_yield = 0.0
        if raw_dy is not None:
            dy_f = float(raw_dy)
            if 0 < dy_f < 0.25:
                div_yield = round(dy_f * 100.0, 2)
            elif 0.25 <= dy_f <= 25.0:
                div_yield = round(dy_f, 2)

        # Trailing P/E
        raw_pe = info.get("trailingPE")
        trailing_pe = round(float(raw_pe), 2) if raw_pe is not None and 0 < float(raw_pe) <= 500 else None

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

        # 5. Extract raw date-verified multi-year CAGRs (skips stub/partial fiscal years)
        def _extract_clean_annual_cagr(df_fin, row_name):
            if df_fin is None or df_fin.empty or row_name not in df_fin.index:
                return None
            s = df_fin.loc[row_name].dropna()
            pairs = sorted([(col, float(val)) for col, val in s.items() if val is not None and float(val) > 0], key=lambda x: x[0], reverse=True)
            if len(pairs) < 2:
                return None

            clean_pairs = [pairs[0]]
            for col_dt, val in pairs[1:]:
                days_gap = (clean_pairs[-1][0] - col_dt).days
                if days_gap >= 300:
                    clean_pairs.append((col_dt, val))

            if len(clean_pairs) < 2:
                return None

            total_years = (clean_pairs[0][0] - clean_pairs[-1][0]).days / 365.25
            if total_years < 0.9:
                return None

            raw_cagr = ((clean_pairs[0][1] / clean_pairs[-1][1]) ** (1.0 / total_years)) - 1.0
            adj_cagr = (((1.0 + raw_cagr) * (1.0 + fx_cagr)) - 1.0) * 100.0
            return adj_cagr if -20.0 <= adj_cagr <= 60.0 else None

        rev_hist_cagr = _extract_clean_annual_cagr(fin, "Total Revenue")
        prof_hist_cagr = _extract_clean_annual_cagr(fin, "Net Income")

        # 6. TTM YoY Revenue & Profit Growth (%) — smooths single-quarter seasonality & one-off spikes
        rev_growth, prof_growth = None, None
        qfin = t.quarterly_financials

        fx_hist = None
        if is_usd_adr_mismatch:
            try:
                fx_hist = yf.Ticker("USDINR=X").history(period="3y")["Close"].dropna()
            except Exception:
                fx_hist = None

        def to_native_val(val, col_date):
            if not is_usd_adr_mismatch:
                return float(val)
            if fx_hist is not None and not fx_hist.empty:
                try:
                    dt_str = str(col_date)[:10]
                    sub = fx_hist.loc[:dt_str]
                    rate = float(sub.iloc[-1]) if not sub.empty else usd_inr
                    return float(val) * rate
                except Exception:
                    pass
            return float(val) * usd_inr

        def compute_ttm_or_blended_yoy(q_series, ann_series):
            # 1. Exact 8-quarter rolling TTM YoY: Sum(Q0..Q3) vs Sum(Q4..Q7)
            if q_series is not None:
                qs = q_series.dropna()
                if len(qs) >= 8:
                    q_vals = [to_native_val(qs.iloc[i], qs.index[i]) for i in range(8)]
                    prev_ttm = sum(q_vals[4:8])
                    curr_ttm = sum(q_vals[0:4])
                    if prev_ttm > 0:
                        return ((curr_ttm / prev_ttm) - 1.0) * 100.0

            # 2. Latest Quarter YoY (Q0 vs Q4)
            q_yoy = None
            if q_series is not None:
                qs = q_series.dropna()
                if len(qs) >= 5 and float(qs.iloc[4]) > 0:
                    v0 = to_native_val(qs.iloc[0], qs.index[0])
                    v4 = to_native_val(qs.iloc[4], qs.index[4])
                    q_yoy = ((v0 / v4) - 1.0) * 100.0

            # 3. Latest Fiscal Year YoY (FY0 vs FY1) from annual financials
            ann_yoy = None
            if ann_series is not None:
                ans = ann_series.dropna()
                if len(ans) >= 2 and float(ans.iloc[1]) > 0:
                    a0 = to_native_val(ans.iloc[0], ans.index[0])
                    a1 = to_native_val(ans.iloc[1], ans.index[1])
                    ann_yoy = ((a0 / a1) - 1.0) * 100.0

            # Blend 50% Latest Annual YoY + 50% Latest Quarter YoY to eliminate single-quarter spikes
            if q_yoy is not None and ann_yoy is not None:
                return (0.5 * ann_yoy) + (0.5 * q_yoy)
            return q_yoy if q_yoy is not None else ann_yoy

        q_rev_s = qfin.loc["Total Revenue"] if (qfin is not None and not qfin.empty and "Total Revenue" in qfin.index) else None
        a_rev_s = fin.loc["Total Revenue"] if (fin is not None and not fin.empty and "Total Revenue" in fin.index) else None
        rg_calc = compute_ttm_or_blended_yoy(q_rev_s, a_rev_s)
        if rg_calc is not None and -80.0 <= rg_calc <= 250.0:
            rev_growth = round(rg_calc, 2)

        q_net_s, a_net_s = None, None
        for net_key in ["Net Income", "Net Income Common Stockholders"]:
            if qfin is not None and not qfin.empty and net_key in qfin.index:
                q_net_s = qfin.loc[net_key]
                break
        for net_key in ["Net Income", "Net Income Common Stockholders"]:
            if fin is not None and not fin.empty and net_key in fin.index:
                a_net_s = fin.loc[net_key]
                break
        pg_calc = compute_ttm_or_blended_yoy(q_net_s, a_net_s)
        if pg_calc is not None and -150.0 <= pg_calc <= 300.0:
            prof_growth = round(pg_calc, 2)

        # Fallback to t.info only if both quarterly and annual series were unavailable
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

        #if haircut_growth is None and rev_growth is not None:
        #    haircut_growth = round(max(5.0, min(25.0, rev_growth * 0.80)), 1)
                
        # TTM-Slowdown Guardrail: Temper multi-year historical CAGR if current TTM revenue growth has decelerated
        eff_rev_cagr = rev_hist_cagr
        if eff_rev_cagr is not None and rev_growth is not None and rev_growth > 0:
            ttm_ceiling = max(rev_growth * 1.25, 10.0)
            eff_rev_cagr = min(eff_rev_cagr, ttm_ceiling)

        haircut_growth = None
        if eff_rev_cagr is not None and prof_hist_cagr is not None:
            capped_prof = min(prof_hist_cagr, eff_rev_cagr + 5.0)
            blended_cagr = (0.70 * eff_rev_cagr) + (0.30 * capped_prof)
            haircut_growth = round(max(5.0, min(25.0, blended_cagr * 0.80)), 1)
        elif eff_rev_cagr is not None:
            haircut_growth = round(max(5.0, min(25.0, eff_rev_cagr * 0.80)), 1)
        elif rev_growth is not None:
            haircut_growth = round(max(5.0, min(25.0, rev_growth * 0.80)), 1)
        elif prof_hist_cagr is not None:
            haircut_growth = round(max(5.0, min(25.0, prof_hist_cagr * 0.80)), 1)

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

        # 7b. Generic Net-Income Owner-Earnings Floor Guard for high-ROIC asset-light compounders
        # Smooths temporary working-capital FCF dips (e.g. ABBOTINDIA) without inflating capital-intensive traps
        if roic_val is not None and roic_val >= 20.0 and fin is not None and not fin.empty:
            net_inc_raw = None
            for nk in ["Net Income", "Net Income Common Stockholders"]:
                if nk in fin.index and not fin.loc[nk].dropna().empty:
                    net_inc_raw = float(fin.loc[nk].dropna().iloc[0])
                    break
            if net_inc_raw is not None and net_inc_raw > 0:
                norm_net_inc = round((net_inc_raw * fx_mult) / scale, 2)
                if base_fcf is None or base_fcf < (0.65 * norm_net_inc):
                    base_fcf = round(0.85 * norm_net_inc, 2)
        
        # 8. Tangible Assets & Net Current Asset Value (NCAV) for newly quick-added stocks
        tangible_str, ncav_str = None, None
        if bs is not None and not bs.empty:
            tot_assets = float(bs.loc["Total Assets"].dropna().iloc[0]) if "Total Assets" in bs.index and not bs.loc["Total Assets"].dropna().empty else None
            tot_liab = float(bs.loc["Total Liabilities Net Minority Interest"].dropna().iloc[0]) if "Total Liabilities Net Minority Interest" in bs.index and not bs.loc["Total Liabilities Net Minority Interest"].dropna().empty else None
            intangibles = 0.0
            for ik in ["Goodwill And Other Intangible Assets", "Goodwill", "Other Intangible Assets"]:
                if ik in bs.index and not bs.loc[ik].dropna().empty:
                    intangibles = max(0.0, float(bs.loc[ik].dropna().iloc[0]))
                    break
            if tot_assets is not None and tot_liab is not None:
                tang_val = ((tot_assets - tot_liab - intangibles) * fx_mult) / scale
                tangible_str = f"${tang_val:,.1f}B" if market == "US" else f"₹{tang_val:,.0f} Cr"

            if ca is not None and tot_liab is not None:
                ncav_val = ((ca - tot_liab) * fx_mult) / scale
                ncav_str = f"${ncav_val:,.1f}B" if market == "US" else f"₹{ncav_val:,.0f} Cr"

        is_bank_flag = bool(magic_out and magic_out.get("isBank"))
        auto_risk_flags = compute_auto_risk_flags(
            t,
            is_bank=is_bank_flag,
            base_fcf=base_fcf
        )
        return {
            "baseFcf": base_fcf,
            "netCash": net_cash,
            "shares": shares,
            "divYield": div_yield,
            "trailingPE": trailing_pe,
            "growth": haircut_growth,
            "revGrowth": rev_growth,
            "profGrowth": prof_growth,
            "roic": roic_val,
            "tangible": tangible_str,
            "ncav": ncav_str,
            "magicParams": magic_out,
            "riskFlags": auto_risk_flags
        }
        
    except Exception as e:
        print(f"DCF fundamentals fetch skipped for {yf_symbol}: {e}")
        return {}

if __name__ == "__main__":
    main()
