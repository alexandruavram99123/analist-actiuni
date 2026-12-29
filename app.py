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
        help="Exemple: BTG (B2Gold), NFGC (New Found Gold), OMV.VI (OMV AG), O (Realty Income), ADC (Agree Realty)"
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
        market_status_html = ""
        try:
            meta = t_live.history_metadata or {}
            tz_name = meta.get("exchangeTimezoneName", "America/New_York")
            ex_tz = ZoneInfo(tz_name)
            reg_period = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
            start_ts = reg_period.get("start")
            end_ts = reg_period.get("end")

            now_ro = datetime.now(ro_tz)
            if start_ts and end_ts:
                start_ro = datetime.fromtimestamp(start_ts, tz=ex_tz).astimezone(ro_tz)
                end_ro = datetime.fromtimestamp(end_ts, tz=ex_tz).astimezone(ro_tz)

                if start_ro <= now_ro <= end_ro:
                    market_status_html = (
                        f'<span class="live-indicator"></span>'
                        f'<small><b>PIAȚĂ DESCHISĂ</b> (se închide la {end_ro.strftime("%H:%M")} ora RO • update la 15s)</small><br>'
                    )
                elif now_ro < start_ro:
                    market_status_html = (
                        f'<span style="display:inline-block;width:10px;height:10px;border-radius:50%;'
                        f'background:#ff5252;margin-right:6px;"></span>'
                        f'<small><b>PIAȚĂ ÎNCHISĂ</b> (se deschide la {start_ro.strftime("%H:%M")} și se închide la {end_ro.strftime("%H:%M")} ora RO)</small><br>'
                    )
                else:
                    market_status_html = (
                        f'<span style="display:inline-block;width:10px;height:10px;border-radius:50%;'
                        f'background:#ff5252;margin-right:6px;"></span>'
                        f'<small><b>PIAȚĂ ÎNCHISĂ</b> (s-a închis la {end_ro.strftime("%H:%M")} ora RO)</small><br>'
                    )
        except Exception:
            market_status_html = '<span class="live-indicator"></span><small>LIVE (update la 15s)</small><br>'

        if not market_status_html:
            market_status_html = '<span class="live-indicator"></span><small>LIVE (update la 15s)</small><br>'

        st.markdown(
            f'{market_status_html}'
            f'<div class="price-box {flash_cls}" style="color:{color};">'
            f'{price_now:.2f} {curr} {arrow} '
            f'<span style="font-size:1rem;">({diff_abs:+.2f} {curr} / {diff_pct:+.2f}% față de ieri)</span></div>',
            unsafe_allow_html=True
        )
    except Exception:
        pass

show_live_price(ticker_input, currency)
st.subheader(f"{name} (`{ticker_input}`)")

m1, m2, m3, m4, m5, m6 = st.columns(6)
m1.metric("Preț curent", f"{current_price:.2f} {currency}")
m2.metric("P/E (TTM)", f"{pe_ratio:.2f}" if pe_ratio else "N/A")
m3.metric("P/B", f"{pb_ratio:.2f}" if pb_ratio else "N/A")
m4.metric("P/FCF", f"{pcf:.2f}" if pcf else "N/A")
m5.metric("Dividend Yield", f"{div_yield*100:.2f}%" if div_yield else "0%")
m6.metric("Țintă Analiști", f"{target_mean:.2f} {currency}" if target_mean else "N/A")

# --- GRAFIC PREȚ ---
st.line_chart(hist["Close"])

# --- BACKTEST: CAZURI SIMILARE DIN TRECUT ---
st.divider()
st.subheader("📊 Cazuri similare din trecut (Backtest)")

hist = hist.copy()
hist["SMA200"] = hist["Close"].rolling(200).mean()
hist["Dist_SMA200"] = (hist["Close"] / hist["SMA200"] - 1) * 100
hist["Ret_3M"] = (hist["Close"].shift(-63) / hist["Close"] - 1) * 100
hist["Ret_6M"] = (hist["Close"].shift(-126) / hist["Close"] - 1) * 100
hist["Ret_12M"] = (hist["Close"].shift(-252) / hist["Close"] - 1) * 100

current_dist = hist["Dist_SMA200"].dropna().iloc[-1] if not hist["Dist_SMA200"].dropna().empty else 0

# Selectăm zile din trecut cu distanță similară față de SMA200 (spațiate la min. 30 zile între ele)
valid = hist.dropna(subset=["Dist_SMA200", "Ret_12M"])
matches_raw = valid[(valid["Dist_SMA200"] >= current_dist - tolerance) & (valid["Dist_SMA200"] <= current_dist + tolerance)]

selected_rows = []
last_date = None
for idx, row in matches_raw.iterrows():
    if last_date is None or (idx - last_date).days >= 30:
        selected_rows.append(row)
        last_date = idx

matches = pd.DataFrame(selected_rows)

st.write(f"În prezent, acțiunea este la **{current_dist:+.1f}%** față de media mobilă pe 200 de zile (SMA200).")

if len(matches) == 0:
    st.info("Nu s-au găsit cazuri similare în această perioadă. Încearcă să mărești toleranța din meniul stânga.")
else:
    if len(matches) < 10:
        st.warning(f"⚠️ Atenție: Doar **{len(matches)} cazuri** similare găsite. Un eșantion mic poate fi influențat de noroc.")

    c1, c2, c3 = st.columns(3)
    for col, label, field in [(c1, "După 3 luni", "Ret_3M"), (c2, "După 6 luni", "Ret_6M"), (c3, "După 12 luni", "Ret_12M")]:
        series = matches[field].dropna()
        win_rate = (series > 0).mean() * 100
        median_ret = series.median()
        best = series.max()
        worst = series.min()
        col.markdown(f"""
        **{label}** ({len(series)} cazuri)
        - Șanse de creștere: **{win_rate:.0f}%**
        - Rezultat tipic (mediană): **{median_ret:+.1f}%**
        - Cel mai bun: **{best:+.1f}%** | Cel mai slab: **{worst:+.1f}%**
        """)

# --- ANALIZĂ AI (GEMINI) ---
st.divider()
st.subheader("🤖 Analiza AI (Personalizată)")

if st.button("Generează analiză completă cu AI", type="primary"):
    api_key = st.secrets.get("GEMINI_API_KEY", "")
    if not api_key:
        st.error("Lipsește cheia `GEMINI_API_KEY` în setările Secrets din Streamlit Cloud.")
    else:
        backtest_summary = "Nu au fost suficiente cazuri similare."
        if len(matches) > 0:
            backtest_summary = (
                f"Cazuri similare găsite: {len(matches)} (distanță față de SMA200: {current_dist:+.1f}%). "
                f"3L mediană: {matches['Ret_3M'].median():+.1f}% (rată succes {(matches['Ret_3M']>0).mean()*100:.0f}%). "
                f"6L mediană: {matches['Ret_6M'].median():+.1f}% (rată succes {(matches['Ret_6M']>0).mean()*100:.0f}%). "
                f"12L mediană: {matches['Ret_12M'].median():+.1f}% (rată succes {(matches['Ret_12M']>0).mean()*100:.0f}%)."
            )

        prompt = f"""
Ești un analist financiar senior care îmi oferă analize obiective, pragmatice și directe, în limba română.
Analizează compania de mai jos folosind metode de evaluare standard (multipli, marjă de siguranță, dividende, comparație cu ținta analiștilor și backtest istoric).

DATE LIVE PENTRU {name} ({ticker_input}):
- Preț curent: {current_price:.2f} {currency}
- P/E (TTM): {pe_ratio} | Forward P/E: {forward_pe}
- P/B: {pb_ratio}
- P/FCF: {pcf}
- Dividend Yield: {f'{div_yield*100:.2f}%' if div_yield else '0%'}
- Debt/Equity: {debt_to_eq}
- Țintă analiști ({analyst_count} analiști): Medie {target_mean} {currency} (Minim {target_low} / Maxim {target_high})
- Backtest istoric: {backtest_summary}

Vreau răspunsul structurat strict astfel:
1. **Concluzie clară:** Este de cumpărat acum, de așteptat sau de evitat? (1-2 propoziții directe).
2. **De ce:** 3-4 puncte scurte bazate STRICT pe cifrele de mai sus.
3. **Preț bun de intrare:** La ce nivel de preț ar exista o marjă reală de siguranță și în ce context/perioadă ar putea apărea.
4. **3 Scenarii pe 12 luni (pentru 1.000 {currency} investiți):** Pesimist, Mediu și Optimist (cu estimări procentuale și valoare finală).
5. **Riscuri și avertisment:** Ce poate strica teza de investiție (menționează dacă eșantionul istoric e prea mic).

Menționează la final că nu este consultanță financiară.
"""
        with st.spinner("AI-ul analizează datele..."):
            try:
                client = genai.Client(api_key=api_key)
                response = client.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=prompt
                )
                st.markdown(response.text)
            except Exception as e:
                st.error(f"Eroare la conectarea cu Gemini API: {e}")
            
