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
    st.header("Setări Analiză")
    ticker_input = st.text_input(
        "Ticker companie",
        value="OMV.VI",
        help="Poți scrie simbolul (ex: O, BTG, OMV.AT) sau numele companiei (ex: Oracle, Apple)."
    ).strip().upper()

    # Conversie automată din format XTB în format Yahoo Finance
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
    # Căutare automată după numele companiei (ex: "oracle" -> "ORCL")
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

@st.fragment(run_every=15)  # actualizează la fiecare 15 secunde
def show_live_price(ticker, curr):
    try:
        t_live = yf.Ticker(ticker)
        fi = t_live.fast_info
        price_now = fi.get("lastPrice")
        prev_close = fi.get("previousClose") or fi.get("regularMarketPreviousClose")
        if not price_now:
            return

        # 1) Animație scurtă (flash) când se mișcă prețul față de acum 15s
        key = f"last_price_{ticker}"
        last_tick = st.session_state.get(key, price_now)
        st.session_state[key] = price_now
        if price_now > last_tick:
            flash_cls = "flash-up"
        elif price_now < last_tick:
            flash_cls = "flash-down"
        else:
            flash_cls = ""

        # 2) Suma, procentul și culoarea/săgeata raportate la închiderea zilei precedente
        base = prev_close if prev_close else price_now
        diff_abs = price_now - base
        diff_pct = (diff_abs / base * 100) if base else 0
        if diff_pct > 0:
            arrow, color = "▲", "#00c853"
        elif diff_pct < 0:
            arrow, color = "▼", "#ff5252"
        else:
            arrow, color = "", "inherit"

        # 3) Status piață + ore în ora României (Europe/Bucharest)
        ro_tz = ZoneInfo("Europe/Bucharest")
        now_ro = datetime.now(ro_tz)
        weekday = now_ro.weekday()  # 0=Luni ... 5=Sâmbătă, 6=Duminică

        is_eu = ticker.endswith((".VI", ".DE", ".PA", ".AS", ".RO", ".L"))
        start_h, start_m = (10, 0) if is_eu else (16, 30)
        end_h, end_m = (18, 30) if is_eu else (23, 0)

        start_ro = now_ro.replace(hour=start_h, minute=start_m, second=0, microsecond=0)
        end_ro = now_ro.replace(hour=end_h, minute=end_m, second=0, microsecond=0)

        if weekday >= 5:
            market_status_html = (
                f'<span style="display:inline-block;width:10px;height:10px;border-radius:50%;'
                f'background:#ff5252;margin-right:6px;"></span>'
                f'<small><b>PIAȚĂ ÎNCHISĂ</b> (weekend • ultima închidere la {end_ro.strftime("%H:%M")} ora RO)</small><br>'
