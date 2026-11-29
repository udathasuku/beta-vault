import os
import sqlite3
import logging
from decimal import Decimal
from typing import List, Any
from sqlalchemy import create_engine, event
from sqlalchemy.types import TypeDecorator, String

logger = logging.getLogger("quant_engine.core")

# --- Precision Math Type Decorator ---
class SQLiteDecimal(TypeDecorator):
    """
    Safely stores high-precision Decimals as strings in SQLite to prevent 
    floating-point degradation during capital compounding over time.
    """
    impl = String
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None:
            return str(value)
        return None

    def process_result_value(self, value, dialect):
        if value is not None:
            return Decimal(value)
        return None

# --- Database Engine & Concurrency Hooks ---
DB_PATH = os.environ.get("DB_PATH", "metrics_trace.db")
if os.environ.get("TESTING", "").upper() == "TRUE" or "pytest" in os.environ.get("PYTEST_CURRENT_TEST", ""):
    DB_PATH = "metrics_trace_test.db"

engine = create_engine(f"sqlite:///{DB_PATH}", connect_args={'check_same_thread': False})

@event.listens_for(engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    """Enforces WAL mode, foreign key constraints, and immediate transaction locking to prevent SQLite_Busy errors."""
    dbapi_connection.isolation_level = None  # Put DBAPI connection into autocommit mode to allow BEGIN IMMEDIATE to manage transactions cleanly
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.execute("PRAGMA temp_store=MEMORY")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA busy_timeout=5000")  # Set busy timeout to 5 seconds to gracefully queue write requests
    cursor.close()

@event.listens_for(engine, "begin")
def do_begin(conn):
    conn.exec_driver_sql("BEGIN IMMEDIATE")

# --- Phase 7 Multi-Portfolio Schema Initialization ---
def init_sqlite_db():
    schema_queries = [
        """
        CREATE TABLE IF NOT EXISTS portfolios (
            portfolio_id TEXT PRIMARY KEY,
            portfolio_name TEXT NOT NULL UNIQUE,
            portfolio_type TEXT NOT NULL,
            total_budget NUMERIC(18, 4) NOT NULL,
            execution_mode TEXT DEFAULT 'COPILOT',
            max_bpr_per_trade_pct NUMERIC(5, 4) DEFAULT 0.1500,
            max_portfolio_beta NUMERIC(10, 4) DEFAULT 400.0000,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS portfolio_ticker_configs (
            portfolio_id TEXT PRIMARY KEY,
            ticker_mode TEXT DEFAULT 'OPEN',
            allowed_tickers TEXT,
            allowed_categories TEXT,
            FOREIGN KEY(portfolio_id) REFERENCES portfolios(portfolio_id) ON DELETE CASCADE
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS strategy_capital_ledgers (
            strategy_id TEXT PRIMARY KEY,
            portfolio_id TEXT NOT NULL,
            strategy_type TEXT NOT NULL,
            starting_capital NUMERIC(18, 4) NOT NULL,
            current_nav NUMERIC(18, 4) NOT NULL,
            high_water_mark NUMERIC(18, 4) NOT NULL,
            volatility_reserve_pct NUMERIC(5, 4) DEFAULT 0.1000,
            performance_multiplier NUMERIC(5, 4) DEFAULT 1.0000,
            FOREIGN KEY(portfolio_id) REFERENCES portfolios(portfolio_id) ON DELETE CASCADE
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS strategy_ledger_entries (
            entry_id INTEGER PRIMARY KEY AUTOINCREMENT,
            strategy_id TEXT NOT NULL,
            record_date DATE NOT NULL,
            eod_nav NUMERIC(18, 4) NOT NULL,
            daily_return_pct NUMERIC(10, 4) NOT NULL,
            FOREIGN KEY(strategy_id) REFERENCES strategy_capital_ledgers(strategy_id) ON DELETE CASCADE,
            UNIQUE(strategy_id, record_date)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS trade_execution_inbox (
            trade_id TEXT PRIMARY KEY,
            portfolio_id TEXT NOT NULL,
            strategy_type TEXT NOT NULL,
            ticker TEXT NOT NULL,
            buying_power_reduction NUMERIC(18, 4) NOT NULL,
            premium_collected NUMERIC(18, 4) NOT NULL,
            cherry_pick_score NUMERIC(10, 4) NOT NULL,
            execution_status TEXT NOT NULL,          -- 'PENDING_REVIEW', 'AUTO_PAPER_EXECUTED', 'REJECTED'
            payload_json TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(portfolio_id) REFERENCES portfolios(portfolio_id) ON DELETE CASCADE
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS closed_trades_log (
            trade_id TEXT PRIMARY KEY,
            portfolio_id TEXT NOT NULL,
            strategy_type TEXT NOT NULL,
            ticker TEXT NOT NULL,
            realized_pnl NUMERIC(18, 4) NOT NULL,
            is_win INTEGER NOT NULL,                 -- 0 or 1
            closed_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(portfolio_id) REFERENCES portfolios(portfolio_id) ON DELETE CASCADE
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS betavault_system_state (
            key_name TEXT PRIMARY KEY,
            key_value TEXT NOT NULL,
            last_updated DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        """,
        "INSERT OR IGNORE INTO betavault_system_state (key_name, key_value) VALUES ('SYSTEM_STATUS', 'ACTIVE');",
        "CREATE INDEX IF NOT EXISTS idx_strategy_ledger_entries_query ON strategy_ledger_entries(strategy_id, record_date DESC);",
        "CREATE INDEX IF NOT EXISTS idx_strategy_capital_ledgers_portfolio_id ON strategy_capital_ledgers(portfolio_id);"
    ]
    
    with engine.begin() as conn:
        for query in schema_queries:
            conn.exec_driver_sql(query)
            
    # Safe ALTER TABLE migrations for existing schemas
    migration_queries = [
        "ALTER TABLE portfolios ADD COLUMN execution_mode TEXT DEFAULT 'COPILOT';",
        "ALTER TABLE portfolios ADD COLUMN max_bpr_per_trade_pct NUMERIC(5, 4) DEFAULT 0.1500;",
        "ALTER TABLE portfolios ADD COLUMN max_portfolio_beta NUMERIC(10, 4) DEFAULT 400.0000;",
        "ALTER TABLE strategy_capital_ledgers ADD COLUMN performance_multiplier NUMERIC(5, 4) DEFAULT 1.0000;"
    ]
    with engine.begin() as conn:
        for query in migration_queries:
            try:
                conn.exec_driver_sql(query)
            except Exception:
                pass
            
    # Seed mock portfolios and strategy ledgers for local testing (disabled for production)
    seed_queries = []
    with engine.begin() as conn:
        for query in seed_queries:
            conn.exec_driver_sql(query)
            
    logger.info("BetaVault double-ledger schema initialized and seeded successfully.")

# --- Context Wrapper for Agents ---
class AntigravitySparkEngine:
    def __init__(self, db_engine):
        self.db = db_engine

    def execute_ssd_read(self, query: str, *params) -> List[Any]:
        with self.db.connect() as conn:
            result = conn.exec_driver_sql(query, params)
            return [dict(row) for row in result.mappings()]

    def execute_async_write(self, query: str, *params):
        with self.db.begin() as conn:
            conn.exec_driver_sql(query, params)

engine_context = AntigravitySparkEngine(engine)
