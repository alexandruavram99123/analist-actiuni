import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
from google import genai
from datetime import datetime
from zoneinfo import ZoneInfo

# --- CONFIGURARE PAGINA ---
st.set_page_config(page_title="Analist AI Acțiuni", page_icon="📈", layout="wide")
st.markdown("""
<style>
@keyframes pulse-green {
  0% { background-color: rgba(0, 200, 83, 0.35); transform: scale(1.03); }
  100% { background-color: transparent; transform: scale(1); }
}
@keyframes pulse-red {
  0% { background-color: rgba(255, 82, 82, 0.35); transform: scale(1.03); }
  100% { background-color: transparent; transform: scale(1); }
}
@keyframes live-dot {
  0% { opacity: 1; }
  50% { opacity: 0.2; }
  100% { opacity: 1; }
}
.price-box {
  display: inline-block;
  padding: 6px 12px;
  border-radius: 10px;
  font-size: 2rem;
  font-weight: 700;
}
.flash-up { animation: pulse-green 1.2s ease-out; color: #00c853; }
.flash-down { animation: pulse-red 1.2s ease-out; color: #ff5252; }
.live-indicator {
  display: inline-block;
  width: 10px; height: 10px;
  border-radius: 50%;
  background-color: #00c853;
  margin-right: 6px;
  animation: live-dot 1.5s infinite;
}
.closed-dot {
  display: inline-block;
  width: 10px; height: 10px;
  border-radius: 50%;
  background-color: #ff5252;
  margin-right: 6px;
}
</style>
""", unsafe_allow_html=True)

# --- SISTEM SIMPLU DE PAROLĂ ---
def check_password():
    if "authenticated" not in st.session_state:
        st.session_state.authenticated = False

    if not st.session_state.authenticated:
        st.title("🔒 Acces Privat")
        pwd = st.text_input("Introdu parola:", type="password")
        if st.button("Intră"):
            correct_pwd = st.secrets.get("APP_PASSWORD", "1234")
            if pwd == correct_pwd:
                st.session_state.authenticated = True
                st.rerun()
            else:
                st.error("Parolă incorectă.")
        return False
    return True

if not check_password():
    st.stop()

# --- TITLU & SIDEBAR ---
st.title("📈 Analistul Meu AI pentru Acțiuni")
st.caption("Date live (Yahoo Finance) + Backtest istoric + Evaluare AI (Gemini)")

with st.sidebar:
  @st.fragment(run_every=15)
def show_metals_bar():
    c_au, c_ag = st.columns(2)
    for col, label, sym in [(c_au, "🥇 Aur (1 oz)", "GC=F"), (c_ag, "🥈 Argint (1 oz)", "SI=F")]:
        try:
            fi = yf.Ticker(sym).fast_info
            p = fi.get("lastPrice")
            prev = fi.get("previousClose") or fi.get("regularMarketPreviousClose") or p
            if p:
                diff = p - prev
                pct = (diff / prev * 100) if prev else 0
                col.metric(label, f"{p:,.2f} USD", f"{diff:+.2f} ({pct:+.2f}%) vs ieri")
        except Exception:
            pass

show_metals_bar()
    st.header("Setări Analiză")
    ticker_input = st.text_input(
        "Ticker companie",
        value="OMV.VI",
        help="Poți scrie simbolul (ex: O, BTG, OMV.AT) sau numele companiei (ex: Oracle, Apple)."
    ).strip().upper()

    xtb_map = {
        ".US": "",
        ".AT": ".VI",
        ".UK": ".L",
        ".FR": ".PA",
        ".NL": ".AS",
    }
    for xtb_ext, yf_ext in xtb_map.items():
        if ticker_input.endswith(xtb_ext):
            ticker_input = ticker_input[:-len(xtb_ext)] + yf_ext
            break

    lookback = st.selectbox("Perioadă istorică (backtest)", ["5y", "10y", "max"], index=1)
    tolerance = st.slider("Toleranță potrivire istorică (%)", 5, 25, 10)

# --- PRELUARE DATE LIVE ---
@st.cache_data(ttl=3600)
def load_stock_data(ticker, period):
    t = yf.Ticker(ticker)
    info = t.info
    hist = t.history(period=period)
    return info, hist

with st.spinner(f"Se încarcă datele live pentru {ticker_input}..."):
    try:
        info, hist = load_stock_data(ticker_input, lookback)
    except Exception as e:
        st.error(f"Eroare la preluarea datelor: {e}")
        st.stop()

if hist.empty:
    try:
        search_res = yf.Search(ticker_input, max_results=5)
        quotes = search_res.quotes if hasattr(search_res, "quotes") else []
        if quotes:
            found_ticker = quotes[0].get("symbol")
            found_name = quotes[0].get("shortname") or quotes[0].get("longname") or found_ticker
            st.info(f"Am căutat după numele **{ticker_input}** → am găsit **{found_name}** (`{found_ticker}`).")
            ticker_input = found_ticker
            info, hist = load_stock_data(ticker_input, lookback)
    except Exception:
        pass

if hist.empty:
    st.warning(f"Nu s-au găsit date pentru `{ticker_input}`. Verifică numele sau simbolul pe Yahoo Finance.")
    st.stop()

# --- EXTRAGERE INDICATORI ---
name = info.get("longName", ticker_input)
currency = info.get("currency", "USD")
current_price = info.get("currentPrice") or hist["Close"].iloc[-1]
pe_ratio = info.get("trailingPE")
forward_pe = info.get("forwardPE")
pb_ratio = info.get("priceToBook")

div_rate = info.get("dividendRate")
if div_rate and current_price:
    div_yield = div_rate / current_price
else:
    raw_yield = info.get("trailingAnnualDividendYield")
    div_yield = raw_yield if raw_yield else 0

target_mean = info.get("targetMeanPrice")
target_low = info.get("targetLowPrice")
target_high = info.get("targetHighPrice")
debt_to_eq = info.get("debtToEquity")
fcf = info.get("freeCashflow")
market_cap = info.get("marketCap")
pcf = (market_cap / fcf) if (market_cap and fcf and fcf > 0) else None
analyst_count = info.get("numberOfAnalystOpinions")

@st.fragment(run_every=15)
def show_live_price(ticker, curr):
    try:
        t_live = yf.Ticker(ticker)
        fi = t_live.fast_info
        price_now = fi.get("lastPrice")
        prev_close = fi.get("previousClose") or fi.get("regularMarketPreviousClose")
        if not price_now:
            return

        key = f"last_price_{ticker}"
        last_tick = st.session_state.get(key, price_now)
        st.session_state[key] = price_now
        if price_now > last_tick:
            flash_cls = "flash-up"
        elif price_now < last_tick:
            flash_cls = "flash-down"
        else:
            flash_cls = ""

        base = prev_close if prev_close else price_now
        diff_abs = price_now - base
        diff_pct = (diff_abs / base * 100) if base else 0
        if diff_pct > 0:
            arrow, color = "▲", "#00c853"
        elif diff_pct < 0:
            arrow, color = "▼", "#ff5252"
        else:
            arrow, color = "", "inherit"

        ro_tz = ZoneInfo("Europe/Bucharest")
        now_ro = datetime.now(ro_tz)
        weekday = now_ro.weekday()

        is_eu = ticker.endswith((".VI", ".DE", ".PA", ".AS", ".RO", ".L"))
        start_h, start_m = (10, 0) if is_eu else (16, 30)
        end_h, end_m = (18, 30) if is_eu else (23, 0)
        start_ro = now_ro.replace(hour=start_h, minute=start_m, second=0, microsecond=0)
        end_ro = now_ro.replace(hour=end_h, minute=end_m, second=0, microsecond=0)
        s_str = start_ro.strftime("%H:%M")
        e_str = end_ro.strftime("%H:%M")

        if weekday >= 5:
            status_html = f'<span class="closed-dot"></span><small><b>PIAȚĂ ÎNCHISĂ</b> (weekend • ultima închidere {e_str} RO)</small><br>'
        elif start_ro <= now_ro <= end_ro:
            status_html = f'<span class="live-indicator"></span><small><b>PIAȚĂ DESCHISĂ</b> (se închide la {e_str} RO • update 15s)</small><br>'
        elif now_ro < start_ro:
            status_html = f'<span class="closed-dot"></span><small><b>PIAȚĂ ÎNCHISĂ</b> (program {s_str}–{e_str} RO)</small><br>'
        else:
            status_html = f'<span class="closed-dot"></span><small><b>PIAȚĂ ÎNCHISĂ</b> (s-a închis la {e_str} RO)</small><br>'

        price_html = f'<div class="price-box {flash_cls}" style="color:{color};">{price_now:.2f} {curr} {arrow} <span style="font-size:1rem;">({diff_abs:+.2f} {curr} / {diff_pct:+.2f}% față de ieri)</span></div>'
        st.markdown(status_html + price_html, unsafe_allow_html=True)
    except Exception:
        pass

show_live_price(ticker_input, currency)
st.subheader(f"{name} (`{ticker_input}`)")

m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("P/E (TTM)", f"{pe_ratio:.2f}" if pe_ratio else "N/A")
m2.metric("P/B", f"{pb_ratio:.2f}" if pb_ratio else "N/A")
m3.metric("P/FCF", f"{pcf:.2f}" if pcf else "N/A")
m4.metric("Dividend Yield", f"{div_yield*100:.2f}%" if div_yield else "0%")
m5.metric("Țintă Analiști", f"{target_mean:.2f} {currency}" if target_mean else "N/A")
# --- GRAFIC PREȚ ---
st.line_chart(hist["Close"])

# --- BACKTEST: CAZURI SIMILARE DIN TRECUT ---
st.divider()
st.subheader("📊 Cazuri similare din trecut (Backtest)")
