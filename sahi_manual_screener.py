
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import streamlit as st


# =====================================================
# CONFIGURATION
# =====================================================

st.set_page_config(
    page_title="SAHI EMA 44 Scanner",
    page_icon="📈",
    layout="wide"
)

IST = ZoneInfo("Asia/Kolkata")

AUTH_URL = "https://apis.sahi.com/api/v1/apikeys/token"
API_URL = "https://direct.sahi.com"
SCRIP_URL = "https://assets.sahi.com/external/instruments.csv"

EMA_PERIOD = 44
ALPHA = 2 / (EMA_PERIOD + 1)

# NIFTY 100 starting universe.
# Symbols are matched against the daily Sahi scrip master.
STOCKS = [
    "ADANIENT", "ADANIPORTS", "APOLLOHOSP", "ASIANPAINT",
    "AXISBANK", "BAJAJ-AUTO", "BAJFINANCE", "BAJAJFINSV",
    "BAJAJHLDNG", "BANDHANBNK", "BANKBARODA", "BEL",
    "BHARTIARTL", "BOSCHLTD", "BPCL", "BRITANNIA",
    "CANBK", "CHOLAFIN", "CIPLA", "COALINDIA",
    "COLPAL", "DABUR", "DIVISLAB", "DLF",
    "DMART", "DRREDDY", "EICHERMOT", "ETERNAL",
    "GAIL", "GODREJCP", "GRASIM", "HAL",
    "HAVELLS", "HCLTECH", "HDFCAMC", "HDFCBANK",
    "HDFCLIFE", "HEROMOTOCO", "HINDALCO", "HINDUNILVR",
    "ICICIBANK", "ICICIGI", "ICICIPRULI", "INDHOTEL",
    "INDUSINDBK", "INDUSTOWER", "INFY", "IOC",
    "IRCTC", "ITC", "JINDALSTEL", "JSWENERGY",
    "JSWSTEEL", "JUBLFOOD", "KOTAKBANK", "LICI",
    "LT", "LTIM", "LTTS", "M&M",
    "MARICO", "MARUTI", "MAXHEALTH", "MOTHERSON",
    "MPHASIS", "MUTHOOTFIN", "NESTLEIND", "NHPC",
    "NMDC", "NTPC", "OBEROIRLTY", "ONGC",
    "PAGEIND", "PAYTM", "PEL", "PERSISTENT",
    "PETRONET", "PFC", "PIDILITIND", "PNB",
    "POWERGRID", "RECLTD", "RELIANCE", "SBICARD",
    "SBILIFE", "SBIN", "SHRIRAMFIN", "SIEMENS",
    "SRF", "SUNPHARMA", "TATACONSUM", "TATAMOTORS",
    "TATASTEEL", "TCS", "TECHM", "TITAN",
    "TORNTPHARM", "TRENT", "TVSMOTOR", "ULTRACEMCO",
    "UNITDSPR", "VEDL", "WIPRO", "ZYDUSLIFE"
]


# =====================================================
# TIMEFRAMES
# =====================================================

TIMEFRAMES = {
    "1 Minute": ("1m", "1m"),
    "2 Minutes": ("1m", "2min"),
    "3 Minutes": ("3m", "3min"),
    "5 Minutes": ("5m", "5min"),
    "10 Minutes": ("5m", "10min"),
    "15 Minutes": ("15m", "15min"),
    "30 Minutes": ("30m", "30min"),
    "1 Hour": ("1h", "1h"),
    "4 Hours": ("1h", "4h"),
    "Daily": ("1d", "1D")
}


# =====================================================
# SECRETS
# =====================================================

def get_secret(*names):
    for name in names:
        value = st.secrets.get(name)
        if value:
            return str(value).strip()
    return None


def get_credentials():
    key_id = get_secret("SAHI_KEY_ID", "SAHI_API_KEY")
    secret = get_secret("SAHI_API_SECRET", "SAHI_SECRET")
    return key_id, secret


# =====================================================
# GENERATE DAILY ACCESS TOKEN
# =====================================================

def generate_token():

    key_id, secret = get_credentials()

    if not key_id or not secret:
        raise ValueError(
            "Add SAHI_KEY_ID and SAHI_API_SECRET in Streamlit Secrets."
        )

    response = requests.post(
        AUTH_URL,
        json={
            "key_id": key_id,
            "secret": secret,
            "scopes": ["marketdata.read"]
        },
        timeout=30
    )

    data = response.json()

    if response.status_code != 200:
        raise ValueError(
            data.get("message", data.get("code", "Authentication failed"))
        )

    token = data.get("access_token")

    if not token:
        raise ValueError("Sahi did not return an access token.")

    st.session_state["sahi_token"] = token
    st.session_state["token_expiry"] = data.get("expires_at")

    return data.get("expires_at", "Not supplied")


# =====================================================
# API REQUEST
# =====================================================

def api_get(path, params=None):

    token = st.session_state.get("sahi_token")

    if not token:
        raise ValueError("Generate your Sahi Access Token first.")

    response = requests.get(
        API_URL + path,
        headers={
            "Authorization": f"Bearer {token}"
        },
        params=params,
        timeout=30
    )

    if response.status_code == 401:
        raise ValueError(
            "Access Token expired. Generate a fresh token."
        )

    if response.status_code == 429:
        raise ValueError(
            "Sahi API rate limit reached. Please wait and try again."
        )

    response.raise_for_status()

    return response.json()


# =====================================================
# DOWNLOAD DAILY SCRIP MASTER
# =====================================================

@st.cache_data(ttl=3600)
def load_scrip_master():

    response = requests.get(
        SCRIP_URL,
        timeout=30
    )

    response.raise_for_status()

    from io import StringIO

    df = pd.read_csv(StringIO(response.text))

    df["symbol"] = df["symbol"].fillna("").astype(str).str.upper()
    df["exchange"] = df["exchange"].fillna("").astype(str).str.upper()
    df["series"] = df["series"].fillna("").astype(str).str.upper()

    df = df[
        (df["exchange"] == "NSE") &
        (df["series"] == "EQ")
    ]

    df["id"] = pd.to_numeric(
        df["id"],
        errors="coerce"
    )

    return df.dropna(subset=["id"])


def resolve_stocks():

    master = load_scrip_master()

    instruments = {}
    missing = []

    for symbol in STOCKS:

        match = master[
            master["symbol"] == symbol
        ]

        if match.empty:
            missing.append(symbol)
        else:
            instruments[symbol] = int(
                match.iloc[0]["id"]
            )

    return instruments, missing


# =====================================================
# HISTORICAL CANDLES
# =====================================================

def get_candles(instrument_id, native_size):

    now = datetime.now(IST)

    if native_size == "1d":
        start = now - timedelta(days=220)
    elif native_size == "1h":
        start = now - timedelta(days=90)
    else:
        start = now - timedelta(days=15)

    start_ms = int(start.timestamp() * 1000)
    end_ms = int(now.timestamp() * 1000)

    data = api_get(
        "/v1/marketdata/candles",
        params={
            "instrument_id": instrument_id,
            "size": native_size,
            "from": start_ms,
            "to": end_ms,
            "include_partial": "false"
        }
    )

    candles = data.get("candles", [])

    if not candles:
        raise ValueError("No historical candles returned.")

    df = pd.DataFrame(
        candles,
        columns=["timestamp", "open", "high", "low", "close", "volume"]
    )

    # Sahi prices are in paise.
    for column in ["open", "high", "low", "close"]:
        df[column] = df[column].astype(float) / 100

    df["timestamp"] = pd.to_datetime(
        df["timestamp"],
        unit="ms",
        utc=True
    ).dt.tz_convert(IST)

    df = df.sort_values("timestamp")
    df = df.set_index("timestamp")

    return df


# =====================================================
# CONSTRUCT REQUESTED TIMEFRAME
# =====================================================

def resample_candles(df, target):

    if target in ("1m", "3min", "5min", "15min",
                  "30min", "1h", "1D"):

        if target == "1m":
            return df

        if target == "3min" and len(df) > 0:
            return df

        if target == "5min" and len(df) > 0:
            return df

        if target == "15min" and len(df) > 0:
            return df

        if target == "30min" and len(df) > 0:
            return df

        if target == "1h" and len(df) > 0:
            return df

        if target == "1D" and len(df) > 0:
            return df

    rule = target

    if target == "2min":
        rule = "2min"

    if target == "10min":
        rule = "10min"

    if target == "4h":
        rule = "4h"

    result = df.resample(
        rule,
        origin="start_day",
        offset="15min" if target != "1D" else None,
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


# =====================================================
# EMA CALCULATION
# =====================================================

def calculate_ema(values):

    if len(values) < EMA_PERIOD:
        return None

    ema = sum(values[:EMA_PERIOD]) / EMA_PERIOD

    for value in values[EMA_PERIOD:]:
        ema = (
            value * ALPHA
            + ema * (1 - ALPHA)
        )

    return ema


def get_ema_values(instrument_id, timeframe):

    native_size, target_size = TIMEFRAMES[timeframe]

    df = get_candles(
        instrument_id,
        native_size
    )

    df = resample_candles(
        df,
        target_size
    )

    # Exclude the latest candle to avoid using an incomplete candle.
    if len(df) > 0:
        df = df.iloc[:-1]

    if len(df) < EMA_PERIOD:
        raise ValueError("Insufficient completed candles.")

    ema_high = calculate_ema(
        df["high"].tolist()
    )

    ema_low = calculate_ema(
        df["low"].tolist()
    )

    if ema_high is None or ema_low is None:
        raise ValueError("EMA calculation failed.")

    return ema_high, ema_low


# =====================================================
# LIVE PRICES - UP TO 100 INSTRUMENTS
# =====================================================

def get_live_prices(instruments):

    ids = list(instruments.values())

    params = [
        ("i", instrument_id)
        for instrument_id in ids
    ]

    data = api_get(
        "/v1/marketdata/ltp",
        params=params
    )

    result = {}

    for symbol, instrument_id in instruments.items():

        item = data.get("data", {}).get(str(instrument_id))

        if item and item.get("last_trade_price") is not None:
            result[symbol] = (
                float(item["last_trade_price"]) / 100
            )

    return result


# =====================================================
# SCAN ENGINE
# =====================================================

def run_scan(timeframe, tolerance):

    instruments, missing = resolve_stocks()

    if not instruments:
        raise ValueError("No NIFTY 100 instruments resolved.")

    ema_values = {}
    failures = []

    progress = st.progress(0)
    status = st.empty()

    total = len(instruments)

    for index, (symbol, instrument_id) in enumerate(
        instruments.items()
    ):

        status.write(
            f"Fetching {symbol} ({index + 1}/{total})"
        )

        try:

            high, low = get_ema_values(
                instrument_id,
                timeframe
            )

            ema_values[symbol] = {
                "EMA High": high,
                "EMA Low": low
            }

        except Exception as error:

            failures.append({
                "Stock": symbol,
                "Reason": str(error)
            })

        progress.progress(
            (index + 1) / total
        )

        # Historical endpoint limit: 2 requests per second.
        if index < total - 1:
            time.sleep(0.55)

    status.write("Fetching live market prices...")

    prices = get_live_prices(instruments)

    high_matches = []
    low_matches = []

    for symbol, values in ema_values.items():

        ltp = prices.get(symbol)

        if ltp is None:
            failures.append({
                "Stock": symbol,
                "Reason": "Live price unavailable"
            })
            continue

        ema_high = values["EMA High"]
        ema_low = values["EMA Low"]

        high_distance = abs(ltp - ema_high) / ema_high * 100
        low_distance = abs(ltp - ema_low) / ema_low * 100

        if high_distance <= tolerance:

            high_matches.append({
                "Stock": symbol,
                "LTP": round(ltp, 2),
                "EMA 44 High": round(ema_high, 2),
                "Distance %": round(high_distance, 4)
            })

        if low_distance <= tolerance:

            low_matches.append({
                "Stock": symbol,
                "LTP": round(ltp, 2),
                "EMA 44 Low": round(ema_low, 2),
                "Distance %": round(low_distance, 4)
            })

    status.success("Scan completed.")

    return high_matches, low_matches, failures, missing


# =====================================================
# DASHBOARD
# =====================================================

st.markdown(
    """
    <style>
    .stApp {
        background-color: white;
    }
    h1, h2, h3 {
        color: #172554;
    }
    div[data-testid="stMetric"] {
        background: #f1f5f9;
        padding: 12px;
        border-radius: 10px;
    }
    </style>
    """,
    unsafe_allow_html=True
)

st.title("📈 SAHI EMA 44 High / Low Scanner")

st.caption(
    "Scanner 2 | NIFTY 100 | Manual Market Data Screener"
)

st.divider()


# =====================================================
# AUTHENTICATION
# =====================================================

st.subheader("🔐 Sahi Authentication")

key_id, secret = get_credentials()

if key_id and secret:
    st.success("Sahi API Key ID and Secret configured.")
else:
    st.warning(
        "Add SAHI_KEY_ID and SAHI_API_SECRET in Streamlit Secrets."
    )

if st.session_state.get("sahi_token"):
    st.success(
        "Access Token generated for this active session."
    )

    if st.session_state.get("token_expiry"):
        st.caption(
            f"Token expiry: {st.session_state['token_expiry']}"
        )

if st.button(
    "🔑 GENERATE / RENEW ACCESS TOKEN",
    use_container_width=True
):

    try:

        with st.spinner("Connecting to Sahi..."):
            expiry = generate_token()

        st.success(
            f"Sahi authentication successful. Token expires: {expiry}"
        )

    except Exception as error:
        st.error(f"Authentication failed: {error}")


st.divider()


# =====================================================
# SCANNER CONTROLS
# =====================================================

st.subheader("Scanner Controls")

col1, col2 = st.columns(2)

with col1:

    timeframe = st.selectbox(
        "Select Timeframe",
        list(TIMEFRAMES.keys()),
        index=3
    )

with col2:

    tolerance = st.number_input(
        "EMA Proximity Tolerance (%)",
        min_value=0.01,
        max_value=0.50,
        value=0.05,
        step=0.01
    )

st.caption(
    "EMA values use completed candles. "
    "Current LTP is compared with both EMA lines."
)

if st.button(
    "🔍 SCAN NOW",
    type="primary",
    use_container_width=True
):

    try:

        if not st.session_state.get("sahi_token"):
            raise ValueError(
                "Generate your Access Token first."
            )

        with st.spinner(
            "Scanning NIFTY 100. Please wait..."
        ):

            high, low, failures, missing = run_scan(
                timeframe,
                tolerance
            )

        st.session_state["high_matches"] = high
        st.session_state["low_matches"] = low
        st.session_state["failures"] = failures
        st.session_state["missing"] = missing

        st.session_state["scan_time"] = (
            datetime.now(IST).strftime(
                "%d-%m-%Y %I:%M:%S %p"
            )
        )

        st.session_state["scan_tf"] = timeframe

        st.success("Scan completed successfully.")

    except Exception as error:
        st.error(f"Scanner error: {error}")


# =====================================================
# RESULTS
# =====================================================

if "scan_time" in st.session_state:

    st.divider()

    st.subheader("Latest Scan Summary")

    col1, col2, col3 = st.columns(3)

    col1.metric("Stocks in Universe", len(STOCKS))

    col2.metric(
        "EMA High Matches",
        len(st.session_state["high_matches"])
    )

    col3.metric(
        "EMA Low Matches",
        len(st.session_state["low_matches"])
    )

    st.caption(
        f"Last scan: {st.session_state['scan_time']} "
        f"| Timeframe: {st.session_state['scan_tf']}"
    )

    st.divider()

    st.subheader("🔵 EMA 44 High — Upper EMA")

    high_df = pd.DataFrame(
        st.session_state["high_matches"]
    )

    if not high_df.empty:
        st.dataframe(
            high_df,
            use_container_width=True,
            hide_index=True
        )
    else:
        st.info("No stocks near EMA 44 High.")

    st.divider()

    st.subheader("🟢 EMA 44 Low — Lower EMA")

    low_df = pd.DataFrame(
        st.session_state["low_matches"]
    )

    if not low_df.empty:
        st.dataframe(
            low_df,
            use_container_width=True,
            hide_index=True
        )
    else:
        st.info("No stocks near EMA 44 Low.")

    combined = []

    for item in st.session_state["high_matches"]:
        combined.append({
            **item,
            "EMA Line": "High"
        })

    for item in st.session_state["low_matches"]:
        combined.append({
            **item,
            "EMA Line": "Low"
        })

    if combined:

        csv_data = pd.DataFrame(
            combined
        ).to_csv(index=False)

        st.download_button(
            "⬇ Download Matching Stocks CSV",
            csv_data,
            file_name="sahi_ema44_matches.csv",
            mime="text/csv",
            use_container_width=True
        )

    with st.expander(
        f"Failed Stocks ({len(st.session_state['failures'])})"
    ):

        if st.session_state["failures"]:
            st.dataframe(
                pd.DataFrame(st.session_state["failures"]),
                use_container_width=True,
                hide_index=True
            )
        else:
            st.success("No failed stocks.")

    with st.expander(
        f"Symbols not found in Sahi master ({len(st.session_state['missing'])})"
    ):

        if st.session_state["missing"]:
            st.write(", ".join(st.session_state["missing"]))
        else:
            st.success("All symbols resolved.")


# =====================================================
# FOOTER
# =====================================================

st.divider()

st.caption(
    "Read-only market-data scanner. "
    "No order placement, automatic BUY/SELL advice "
    "or Telegram alerts."
)
