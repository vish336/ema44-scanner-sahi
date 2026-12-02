
import streamlit as st
import pandas as pd
import requests
import hmac
import time
import io
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

# ============================================================
# SAHI EMA 44 HIGH / LOW SCANNER
# Market data only - NO order placement
# ============================================================

st.set_page_config(
    page_title="Sahi EMA 44 Scanner",
    page_icon="📊",
    layout="wide"
)

IST = ZoneInfo("Asia/Kolkata")
AUTH_URL = "https://apis.sahi.com/api/v1/apikeys/token"
DATA_URL = "https://direct.sahi.com"
SCRIP_MASTER_URL = "https://assets.sahi.com/external/instruments.csv"

# ============================================================
# PASSWORD PROTECTION
# Configure APP_PASSWORD in Streamlit Secrets.
# ============================================================

def require_login():
    if st.session_state.get("authenticated", False):
        return

    st.title("🔐 Sahi EMA 44 Scanner")
    st.subheader("Secure Login")

    if "login_attempts" not in st.session_state:
        st.session_state.login_attempts = 0

    if st.session_state.login_attempts >= 5:
        st.error("Too many incorrect attempts. Reload the app to try again.")
        st.stop()

    with st.form("login_form"):
        password = st.text_input(
            "Enter scanner password",
            type="password"
        )
        submitted = st.form_submit_button("Login", use_container_width=True)

    if submitted:
        try:
            correct_password = str(st.secrets["APP_PASSWORD"])
        except Exception:
            st.error("APP_PASSWORD is missing from Streamlit Secrets.")
            st.stop()

        if hmac.compare_digest(password, correct_password):
            st.session_state.authenticated = True
            st.session_state.login_attempts = 0
            st.rerun()
        else:
            st.session_state.login_attempts += 1
            st.error("Incorrect password.")

    st.stop()


require_login()

# ============================================================
# STOCK UNIVERSE
# NSE symbols used to match the Sahi instrument master.
# Review the list against the latest Nifty 100 constituents.
# ============================================================

NIFTY_100 = [
    "ABB", "ACC", "ADANIENSOL", "ADANIENT", "ADANIGREEN",
    "ADANIPORTS", "ADANIPOWER", "AMBUJACEM", "APOLLOHOSP",
    "ASIANPAINT", "ATGL", "AUBANK", "AUROPHARMA", "AXISBANK",
    "BAJAJ-AUTO", "BAJAJFINSV", "BAJFINANCE", "BANDHANBNK",
    "BANKBARODA", "BEL", "BHARTIARTL", "BOSCHLTD", "BPCL",
    "BRITANNIA", "CANBK", "CHOLAFIN", "CIPLA", "COALINDIA",
    "COFORGE", "COLPAL", "DABUR", "DLF", "DMART",
    "DRREDDY", "EICHERMOT", "ETERNAL", "FEDERALBNK",
    "GAIL", "GODREJCP", "GRASIM", "HAL", "HAVELLS",
    "HCLTECH", "HDFCAMC", "HDFCBANK", "HDFCLIFE",
    "HEROMOTOCO", "HINDALCO", "HINDPETRO", "HINDUNILVR",
    "ICICIBANK", "ICICIGI", "ICICIPRULI", "INDHOTEL",
    "INDIGO", "INDUSINDBK", "INFY", "IOC", "IRCTC",
    "ITC", "JINDALSTEL", "JIOFIN", "JSWENERGY", "JSWSTEEL",
    "KOTAKBANK", "LICI", "LT", "LTIM", "M&M",
    "MARICO", "MARUTI", "MAXHEALTH", "MOTHERSON",
    "NAUKRI", "NESTLEIND", "NHPC", "NTPC", "ONGC",
    "PERSISTENT", "PIDILITIND", "PIIND", "PNB", "POWERGRID",
    "RECLTD", "RELIANCE", "SBICARD", "SBILIFE", "SBIN",
    "SHREECEM", "SHRIRAMFIN", "SIEMENS", "SUNPHARMA",
    "TATACONSUM", "TATAMOTORS", "TATASTEEL", "TCS",
    "TECHM", "TITAN", "TORNTPHARM", "TRENT", "TVSMOTOR",
    "ULTRACEMCO", "UNITDSPR", "VEDL", "WIPRO", "ZOMATO"
]

# ============================================================
# TIMEFRAMES
# Sahi native intervals: 1m, 3m, 5m, 15m, 30m, 1h, 1d.
# Other intervals are built from smaller candles.
# ============================================================

TIMEFRAMES = {
    "1 Minute": "1m",
    "2 Minutes": "2m",
    "3 Minutes": "3m",
    "5 Minutes": "5m",
    "10 Minutes": "10m",
    "15 Minutes": "15m",
    "30 Minutes": "30m",
    "1 Hour": "1h",
    "4 Hours": "4h",
    "Daily": "1d"
}

NATIVE_INTERVALS = {
    "1m", "3m", "5m", "15m", "30m", "1h", "1d"
}

# ============================================================
# SAHI CREDENTIALS AND TOKEN
# Add SAHI_KEY_ID and SAHI_API_SECRET to Streamlit Secrets.
# ============================================================

def get_sahi_credentials():
    key_id = st.secrets.get("SAHI_KEY_ID", "")
    secret = st.secrets.get("SAHI_API_SECRET", "")

    if not key_id or not secret:
        raise ValueError(
            "SAHI_KEY_ID or SAHI_API_SECRET is missing "
            "from Streamlit Secrets."
        )

    return str(key_id), str(secret)


def generate_access_token():
    key_id, secret = get_sahi_credentials()

    response = requests.post(
        AUTH_URL,
        json={
            "key_id": key_id,
            "secret": secret,
            "scopes": ["marketdata.read"]
        },
        timeout=20
    )

    if response.status_code != 200:
        raise RuntimeError(
            f"Sahi authentication failed: {response.text[:500]}"
        )

    data = response.json()

    token = data.get("access_token")

    if not token and isinstance(data.get("data"), dict):
        token = data["data"].get("access_token")

    if not token:
        raise RuntimeError(
            "Sahi did not return an access_token. "
            f"Response: {str(data)[:500]}"
        )

    st.session_state.sahi_token = token
    st.session_state.token_created = datetime.now(IST)

    return token


def get_access_token():
    token = st.session_state.get("sahi_token")

    if not token:
        return generate_access_token()

    created = st.session_state.get("token_created")

    if created and datetime.now(IST) - created > timedelta(hours=20):
        return generate_access_token()

    return token


def sahi_headers():
    return {
        "Authorization": f"Bearer {get_access_token()}",
        "Accept": "application/json"
    }


# ============================================================
# INSTRUMENT MASTER
# ============================================================

@st.cache_data(ttl=3600, show_spinner=False)
def load_instrument_master():
    response = requests.get(SCRIP_MASTER_URL, timeout=30)
    response.raise_for_status()

    df = pd.read_csv(io.BytesIO(response.content))
    df.columns = [str(c).strip().lower() for c in df.columns]

    required = {"id", "symbol", "exchange", "series"}
    if not required.issubset(set(df.columns)):
        raise ValueError(
            "Sahi instrument master format has changed. "
            f"Available columns: {list(df.columns)}"
        )

    df["symbol"] = df["symbol"].astype(str).str.strip().str.upper()
    df["exchange"] = df["exchange"].astype(str).str.strip().str.upper()
    df["series"] = df["series"].astype(str).str.strip().str.upper()

    df = df[
        (df["exchange"] == "NSE") &
        (df["series"] == "EQ")
    ].copy()

    df["id"] = df["id"].astype(str)
    return df.drop_duplicates(subset=["symbol"])


def get_stock_instruments():
    master = load_instrument_master()

    selected = master[master["symbol"].isin(NIFTY_100)].copy()

    missing = sorted(set(NIFTY_100) - set(selected["symbol"]))

    return selected, missing


# ============================================================
# HISTORICAL CANDLE DATA
# ============================================================

def parse_candle_response(payload):
    rows = None

    if isinstance(payload, list):
        rows = payload

    elif isinstance(payload, dict):
        rows = payload.get("candles")

        if rows is None and isinstance(payload.get("data"), list):
            rows = payload["data"]

        if rows is None and isinstance(payload.get("data"), dict):
            rows = payload["data"].get("candles")

    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(
        rows,
        columns=["timestamp", "open", "high", "low", "close", "volume"]
    )

    # Sahi timestamps are epoch milliseconds.
    df["timestamp"] = pd.to_datetime(
        pd.to_numeric(df["timestamp"], errors="coerce"),
        unit="ms",
        utc=True
    ).dt.tz_convert(IST)

    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    # Sahi candle prices are in paise. Convert to rupees.
    for col in ["open", "high", "low", "close"]:
        df[col] = df[col] / 100.0

    df = df.dropna(subset=["timestamp", "high", "low"])
    df = df.sort_values("timestamp")
    df = df.drop_duplicates(subset=["timestamp"])
    df = df.set_index("timestamp")

    return df


def fetch_candles(instrument_id, interval):
    now = datetime.now(IST)

    if interval == "1d":
        start = now - timedelta(days=250)
    elif interval == "1h":
        start = now - timedelta(days=45)
    else:
        start = now - timedelta(days=12)

    params = {
        "instrument_id": str(instrument_id),
        "size": interval,
        "from": int(start.astimezone(timezone.utc).timestamp() * 1000),
        "to": int(now.astimezone(timezone.utc).timestamp() * 1000),
        "include_partial": "false"
    }

    response = requests.get(
        f"{DATA_URL}/v1/marketdata/candles",
        headers=sahi_headers(),
        params=params,
        timeout=25
    )

    if response.status_code == 401:
        st.session_state.pop("sahi_token", None)
        raise RuntimeError("Sahi token expired or is invalid. Please retry.")

    if response.status_code == 429:
        raise RuntimeError("Sahi API rate limit reached. Please wait and retry.")

    response.raise_for_status()

    return parse_candle_response(response.json())


# ============================================================
# SESSION-ALIGNED RESAMPLING
# Intraday candles are aligned to 09:15 IST.
# ============================================================

def resample_intraday(df, minutes):
    if df.empty:
        return df

    result = df.resample(
        f"{minutes}min",
        origin="start_day",
        offset="15min",
        label="left",
        closed="left"
    ).agg({
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last",
        "volume": "sum"
    })

    result = result.dropna(subset=["open", "high", "low", "close"])

    return result


def make_timeframe(df, timeframe):
    if df.empty:
        return df

    if timeframe in NATIVE_INTERVALS:
        return df

    if timeframe == "2m":
        return resample_intraday(df, 2)

    if timeframe == "10m":
        return resample_intraday(df, 10)

    if timeframe == "4h":
        # Build 4-hour candles from 1-hour data.
        # The first candle starts at 09:15 IST.
        return resample_intraday(df, 240)

    return df


# ============================================================
# EMA CALCULATION AND TOUCH SCANNER
# ============================================================

def calculate_ema(df):
    result = df.copy()

    result["EMA44_HIGH"] = result["high"].ewm(
        span=44,
        adjust=False,
        min_periods=44
    ).mean()

    result["EMA44_LOW"] = result["low"].ewm(
        span=44,
        adjust=False,
        min_periods=44
    ).mean()

    return result


def scan_one_stock(symbol, instrument_id, timeframe, tolerance):
    # Use 1m candles as the base for 2m and 10m.
    # Use 1h candles as the base for 4h.
    if timeframe in ("2m", "10m"):
        source_interval = "1m"
    elif timeframe == "4h":
        source_interval = "1h"
    else:
        source_interval = timeframe

    candles = fetch_candles(instrument_id, source_interval)

    if candles.empty:
        return None, None

    candles = make_timeframe(candles, timeframe)

    if candles.empty:
        return None, None

    # Do not use an unfinished current candle.
    now = pd.Timestamp.now(tz=IST)

    if timeframe == "1d":
        today = now.normalize()
        candles = candles[candles.index < today]
    else:
        durations = {
            "1m": 1, "2m": 2, "3m": 3, "5m": 5,
            "10m": 10, "15m": 15, "30m": 30,
            "1h": 60, "4h": 240
        }
        duration = durations[timeframe]
        candles = candles[
            candles.index + pd.Timedelta(minutes=duration) <= now
        ]

    if len(candles) < 45:
        return None, None

    candles = calculate_ema(candles)

    latest = candles.iloc[-1]

    if pd.isna(latest["EMA44_HIGH"]) or pd.isna(latest["EMA44_LOW"]):
        return None, None

    high_ema = float(latest["EMA44_HIGH"])
    low_ema = float(latest["EMA44_LOW"])

    # Match if the candle's range comes within the selected
    # percentage tolerance of the EMA level.
    high_distance = min(
        abs(float(latest["high"]) - high_ema),
        abs(float(latest["low"]) - high_ema),
        0 if float(latest["low"]) <= high_ema <= float(latest["high"]) else float("inf")
    )

    low_distance = min(
        abs(float(latest["high"]) - low_ema),
        abs(float(latest["low"]) - low_ema),
        0 if float(latest["low"]) <= low_ema <= float(latest["high"]) else float("inf")
    )

    high_tolerance = high_ema * tolerance / 100
    low_tolerance = low_ema * tolerance / 100

    high_match = high_distance <= high_tolerance
    low_match = low_distance <= low_tolerance

    timestamp = latest.name.strftime("%d-%m-%Y %H:%M")

    high_result = None
    low_result = None

    if high_match:
        high_result = {
            "Stock": symbol,
            "Time": timestamp,
            "Close": round(float(latest["close"]), 2),
            "EMA 44 High": round(high_ema, 2),
            "Distance": round(high_distance, 4),
            "Tolerance %": tolerance
        }

    if low_match:
        low_result = {
            "Stock": symbol,
            "Time": timestamp,
            "Close": round(float(latest["close"]), 2),
            "EMA 44 Low": round(low_ema, 2),
            "Distance": round(low_distance, 4),
            "Tolerance %": tolerance
        }

    return high_result, low_result


# ============================================================
# DASHBOARD
# ============================================================

st.title("📊 Sahi EMA 44 High / Low Scanner")

st.caption(
    "Manual market-data scanner | Nifty 100 universe | "
    "No automatic trading or order placement"
)

with st.sidebar:
    st.header("Scanner Settings")

    selected_timeframe_name = st.selectbox(
        "Select Timeframe",
        list(TIMEFRAMES.keys()),
        index=3
    )

    selected_timeframe = TIMEFRAMES[selected_timeframe_name]

    tolerance = st.number_input(
        "EMA Touch Tolerance (%)",
        min_value=0.01,
        max_value=2.00,
        value=0.05,
        step=0.01,
        format="%.2f"
    )

    st.divider()

    st.write("**EMA Settings**")
    st.write("EMA Period: 44")
    st.write("Upper EMA: High")
    st.write("Lower EMA: Low")

    st.divider()

    if st.button("Logout", use_container_width=True):
        st.session_state.authenticated = False
        st.session_state.pop("sahi_token", None)
        st.rerun()


col1, col2, col3 = st.columns(3)

with col1:
    st.metric("Stock Universe", "Nifty 100")

with col2:
    st.metric("Selected Timeframe", selected_timeframe_name)

with col3:
    st.metric("EMA Period", "44")


st.info(
    "Click Scan Now to check the selected timeframe. "
    "Each stock is scanned using Sahi historical market data."
)

scan_button = st.button(
    "🔍 SCAN NOW",
    type="primary",
    use_container_width=True
)

if scan_button:
    high_results = []
    low_results = []
    errors = []
    scanned = 0

    progress = st.progress(0)
    status = st.empty()

    try:
        with st.spinner("Loading Sahi instrument master..."):
            instruments, missing_symbols = get_stock_instruments()

        if instruments.empty:
            st.error("No matching NSE equity instruments found.")
            st.stop()

        if missing_symbols:
            st.warning(
                "Symbols not found in the Sahi instrument master: "
                + ", ".join(missing_symbols)
            )

        total = len(instruments)

        for index, row in enumerate(
            instruments.itertuples(index=False),
            start=1
        ):
            symbol = str(row.symbol)
            instrument_id = str(row.id)

            status.write(
                f"Scanning {symbol} ({index}/{total})..."
            )

            try:
                high_match, low_match = scan_one_stock(
                    symbol,
                    instrument_id,
                    selected_timeframe,
                    tolerance
                )

                if high_match:
                    high_results.append(high_match)

                if low_match:
                    low_results.append(low_match)

                scanned += 1

            except Exception as exc:
                errors.append({
                    "Stock": symbol,
                    "Error": str(exc)[:250]
                })

                # Stop if authentication has failed.
                if "401" in str(exc) or "token" in str(exc).lower():
                    status.error(str(exc))
                    break

            progress.progress(index / total)

            # Sahi historical candles endpoint is rate limited.
            time.sleep(0.55)

        st.session_state.last_high_results = high_results
        st.session_state.last_low_results = low_results
        st.session_state.last_errors = errors
        st.session_state.last_scanned = scanned
        st.session_state.last_timeframe = selected_timeframe_name
        st.session_state.last_scan_time = datetime.now(IST).strftime(
            "%d-%m-%Y %H:%M:%S"
        )

        status.success("Scan completed.")

    except Exception as exc:
        st.error(f"Scanner error: {exc}")


# ============================================================
# RESULTS
# ============================================================

if "last_high_results" in st.session_state:
    st.divider()

    st.subheader("Scan Summary")

    a, b, c = st.columns(3)

    with a:
        st.metric(
            "Stocks Scanned",
            st.session_state.get("last_scanned", 0)
        )

    with b:
        st.metric(
            "EMA High Matches",
            len(st.session_state.last_high_results)
        )

    with c:
        st.metric(
            "EMA Low Matches",
            len(st.session_state.last_low_results)
        )

    st.caption(
        f"Last scan: {st.session_state.get('last_scan_time', '-')}"
        f" | Timeframe: {st.session_state.get('last_timeframe', '-')}"
    )

    tab_high, tab_low, tab_errors = st.tabs([
        "🔴 EMA 44 HIGH",
        "🟢 EMA 44 LOW",
        "⚠️ Errors"
    ])

    with tab_high:
        st.subheader("Stocks touching EMA 44 High")

        high_df = pd.DataFrame(st.session_state.last_high_results)

        if high_df.empty:
            st.info("No EMA 44 High matches found.")
        else:
            st.dataframe(
                high_df,
                use_container_width=True,
                hide_index=True
            )

            st.download_button(
                "Download EMA High CSV",
                data=high_df.to_csv(index=False).encode("utf-8"),
                file_name="sahi_ema44_high.csv",
                mime="text/csv"
            )

    with tab_low:
        st.subheader("Stocks touching EMA 44 Low")

        low_df = pd.DataFrame(st.session_state.last_low_results)

        if low_df.empty:
            st.info("No EMA 44 Low matches found.")
        else:
            st.dataframe(
                low_df,
                use_container_width=True,
                hide_index=True
            )

            st.download_button(
                "Download EMA Low CSV",
                data=low_df.to_csv(index=False).encode("utf-8"),
                file_name="sahi_ema44_low.csv",
                mime="text/csv"
            )

    with tab_errors:
        error_df = pd.DataFrame(st.session_state.last_errors)

        if error_df.empty:
            st.success("No errors reported.")
        else:
            st.dataframe(
                error_df,
                use_container_width=True,
                hide_index=True
            )

            st.download_button(
                "Download Error Report",
                data=error_df.to_csv(index=False).encode("utf-8"),
                file_name="sahi_scanner_errors.csv",
                mime="text/csv"
            )

st.divider()

st.caption(
    "Data source: Sahi Market Data API. "
    "This application is for market-data analysis only. "
    "It does not place, modify, or cancel orders."
)
