"""
modules/portfolio.py — Virtual paper trading backed by SQLite
Starting cash: Rs 10,00,000. All trades are simulated (no real broker).
P&L uses live yfinance prices.
"""
import uuid, sqlite3, logging
from datetime import datetime
from typing import Optional
from pathlib import Path
import pytz

logger = logging.getLogger(__name__)
IST = pytz.timezone("Asia/Kolkata")

_PROJECT_ROOT = Path(__file__).parent.parent
_DATA_DIR     = _PROJECT_ROOT / "data"
DB_PATH       = str(_DATA_DIR / "portfolio.db")
STARTING_CASH = 1_000_000.0

def _conn():
    c = sqlite3.connect(DB_PATH, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c

def init_db():
    _DATA_DIR.mkdir(exist_ok=True)
    with _conn() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS positions (
            symbol     TEXT PRIMARY KEY,
            qty        INTEGER NOT NULL,
            avg_price  REAL NOT NULL,
            side       TEXT NOT NULL DEFAULT 'BUY',
            created_at TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS trades (
            order_id   TEXT PRIMARY KEY,
            symbol     TEXT NOT NULL,
            qty        INTEGER NOT NULL,
            price      REAL NOT NULL,
            side       TEXT NOT NULL,
            pnl        REAL DEFAULT 0,
            created_at TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS account (
            key TEXT PRIMARY KEY, value TEXT NOT NULL)""")
        db.execute("INSERT OR IGNORE INTO account VALUES ('cash_balance',?)",
                   (str(STARTING_CASH),))
        db.commit()
    logger.info(f"Portfolio DB ready at {DB_PATH}")

def _get_cash(db) -> float:
    row = db.execute("SELECT value FROM account WHERE key='cash_balance'").fetchone()
    return float(row["value"]) if row else STARTING_CASH

def place_virtual_trade(symbol: str, qty: int, side: str,
                        price: Optional[float] = None,
                        stop_loss: Optional[float] = None,
                        target: Optional[float] = None) -> dict:
    """
    Execute a virtual BUY or SELL at live market price.
    Updates SQLite positions and cash balance.
    Returns EXACT schema: {order_id, symbol, qty, side, executed_price,
    total_value, is_live_price, status, timestamp}
    """
    from modules.market_data import get_live_price
    sym          = symbol.upper().strip()
    side         = side.upper().strip()
    is_live_price = True

    if price is None:
        pd   = get_live_price(sym)
        price = pd["price"]
        is_live_price = pd.get("is_live", True)

    if qty <= 0:    raise ValueError("qty must be > 0")
    if price <= 0:  raise ValueError("price must be > 0")
    if side not in ("BUY","SELL"): raise ValueError("side must be BUY or SELL")

    order_id = str(uuid.uuid4())[:8].upper()
    ts        = datetime.now(IST).isoformat()

    with _conn() as db:
        cash     = _get_cash(db)
        existing = db.execute("SELECT * FROM positions WHERE symbol=?", (sym,)).fetchone()

        if side == "BUY":
            trade_val = round(price * qty, 2)
            if trade_val > cash:
                raise ValueError(f"Insufficient funds — need Rs{trade_val:,.0f}, have Rs{cash:,.0f}")
            if existing:
                old_qty, old_avg = existing["qty"], existing["avg_price"]
                new_qty = old_qty + qty
                new_avg = (old_qty * old_avg + qty * price) / new_qty
                db.execute("UPDATE positions SET qty=?, avg_price=? WHERE symbol=?",
                           (new_qty, new_avg, sym))
            else:
                db.execute("INSERT INTO positions VALUES (?,?,?,?,?)",
                           (sym, qty, price, "BUY", ts))
            db.execute("UPDATE account SET value=? WHERE key='cash_balance'",
                       (str(round(cash - trade_val, 2)),))
            db.execute("INSERT INTO trades VALUES (?,?,?,?,?,?,?)",
                       (order_id, sym, qty, price, "BUY", 0.0, ts))
            db.commit()
            return {"order_id": order_id, "symbol": sym, "qty": qty, "side": "BUY",
                    "executed_price": round(price, 2), "total_value": trade_val,
                    "is_live_price": is_live_price, "status": "FILLED", "timestamp": ts}

        else:  # SELL
            if not existing:
                raise ValueError(f"No open position in {sym} to sell")
            sell_qty  = min(qty, existing["qty"])
            avg_price = existing["avg_price"]
            pnl       = round((price - avg_price) * sell_qty, 2)
            proceeds  = round(price * sell_qty, 2)
            if sell_qty >= existing["qty"]:
                db.execute("DELETE FROM positions WHERE symbol=?", (sym,))
            else:
                db.execute("UPDATE positions SET qty=? WHERE symbol=?",
                           (existing["qty"] - sell_qty, sym))
            db.execute("UPDATE account SET value=? WHERE key='cash_balance'",
                       (str(round(cash + proceeds, 2)),))
            db.execute("INSERT INTO trades VALUES (?,?,?,?,?,?,?)",
                       (order_id, sym, sell_qty, price, "SELL", pnl, ts))
            db.commit()
            return {"order_id": order_id, "symbol": sym, "qty": sell_qty, "side": "SELL",
                    "executed_price": round(price, 2), "total_value": proceeds,
                    "is_live_price": is_live_price, "realised_pnl": pnl,
                    "status": "FILLED", "timestamp": ts}

def get_portfolio_pnl() -> dict:
    """
    Returns live P&L for all open positions.
    EXACT schema: {positions[], total_invested, current_value,
    total_pnl, total_pnl_pct, cash_balance, timestamp}
    """
    from modules.market_data import get_live_price
    with _conn() as db:
        rows     = db.execute("SELECT * FROM positions").fetchall()
        cash_row = db.execute("SELECT value FROM account WHERE key='cash_balance'").fetchone()
    cash = float(cash_row["value"]) if cash_row else STARTING_CASH

    pos_list = []
    total_invested = total_current = 0.0

    for row in rows:
        sym   = row["symbol"]
        qty   = row["qty"]
        entry = row["avg_price"]
        try:
            ld        = get_live_price(sym)
            cur_price = ld["price"]
            is_live   = ld.get("is_live", True)
        except Exception:
            cur_price = entry
            is_live   = False

        invested    = entry * qty
        current     = cur_price * qty
        pnl         = round(current - invested, 2)
        pnl_pct     = round(pnl / invested * 100, 2) if invested > 0 else 0.0
        pos_list.append({"symbol": sym, "qty": qty, "side": row["side"],
                         "entry_price":   round(entry,     2),
                         "current_price": round(cur_price, 2),
                         "pnl":           pnl,
                         "pnl_pct":       pnl_pct,
                         "is_live_price": is_live})
        total_invested += invested
        total_current  += current

    total_pnl     = round(total_current - total_invested, 2)
    total_pnl_pct = round(total_pnl / total_invested * 100, 2) if total_invested > 0 else 0.0

    return {
        "positions":      pos_list,
        "total_invested": round(total_invested, 2),
        "current_value":  round(total_current,  2),
        "total_pnl":      total_pnl,
        "total_pnl_pct":  total_pnl_pct,
        "cash_balance":   round(cash, 2),
        "note":           "Virtual paper portfolio — no real trades",
        "timestamp":      datetime.now(IST).isoformat(),
    }

def get_trade_history(limit: int = 20) -> dict:
    with _conn() as db:
        rows = db.execute("SELECT * FROM trades ORDER BY created_at DESC LIMIT ?",
                          (limit,)).fetchall()
    trades = [{"order_id": r["order_id"], "symbol": r["symbol"], "qty": r["qty"],
               "price": r["price"], "side": r["side"], "pnl": r["pnl"],
               "timestamp": r["created_at"]} for r in rows]
    return {"trades": trades, "count": len(trades),
            "timestamp": datetime.now(IST).isoformat()}
