import os
import time
import pytest
import sqlite3
import threading
import logging
from decimal import Decimal
from sqlalchemy import Table, Column, String, MetaData, select
from quant_engine.core import (
    engine,
    engine_context,
    init_sqlite_db,
    DB_PATH,
    SQLiteDecimal
)
from quant_engine.agents.executive import (
    check_systemic_breaker,
    validate_ticker_eligibility
)

# Setup logging to stdout for detailed execution diagnostics
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(threadName)s: %(message)s")
logger = logging.getLogger("test_betavault_architecture")

@pytest.fixture(scope="function", autouse=True)
def setup_teardown_db():
    # Enforce that we are running against the test database
    assert "test" in DB_PATH, f"Expected test database path, got {DB_PATH}"
    
    # Close any existing connections and clean up previous DB files
    engine.dispose()
    for suffix in ["", "-wal", "-shm"]:
        file_path = f"{DB_PATH}{suffix}"
        if os.path.exists(file_path):
            try:
                os.remove(file_path)
            except OSError:
                pass

    # Initialize the database schema
    init_sqlite_db()
    
    # Clear seed data for absolute test isolation
    with engine.begin() as conn:
        conn.exec_driver_sql("DELETE FROM strategy_ledger_entries;")
        conn.exec_driver_sql("DELETE FROM strategy_capital_ledgers;")
        conn.exec_driver_sql("DELETE FROM portfolio_ticker_configs;")
        conn.exec_driver_sql("DELETE FROM portfolios;")
        conn.exec_driver_sql("UPDATE betavault_system_state SET key_value = 'ACTIVE' WHERE key_name = 'SYSTEM_STATUS';")
    
    yield
    
    # Teardown: close all connections and remove database files
    engine.dispose()
    for suffix in ["", "-wal", "-shm"]:
        file_path = f"{DB_PATH}{suffix}"
        if os.path.exists(file_path):
            try:
                os.remove(file_path)
            except OSError:
                pass


def test_sqlite_decimal_precision():
    """
    Test 1: SQLiteDecimal Precision
    Inserts a high-precision Decimal value (e.g. 5000.1005) into the database,
    reads it back, and asserts that it remains an exact Decimal('5000.1005')
    without float rounding or conversion errors. Also verifies that it is
    stored as a string in the database.
    """
    logger.info("Starting test_sqlite_decimal_precision")
    
    # Create a temporary table using SQLiteDecimal
    metadata = MetaData()
    test_table = Table(
        'test_precision_ledger',
        metadata,
        Column('id', String, primary_key=True),
        Column('high_precision_val', SQLiteDecimal)
    )
    metadata.create_all(engine)
    
    try:
        # Insert a high-precision Decimal
        inserted_val = Decimal('5000.10054321987654321')
        with engine.begin() as conn:
            conn.execute(test_table.insert().values(id='strat_1', high_precision_val=inserted_val))
            
        # Read back via SQLAlchemy (which uses SQLiteDecimal.process_result_value)
        with engine.connect() as conn:
            stmt = select(test_table.c.high_precision_val).where(test_table.c.id == 'strat_1')
            result_val = conn.execute(stmt).scalar()
            
            # Assert exact match and type
            assert result_val == inserted_val
            assert isinstance(result_val, Decimal)
            
            # Verify the raw DB value is stored as a String to prevent float degradation
            raw_row = conn.exec_driver_sql(
                "SELECT high_precision_val FROM test_precision_ledger WHERE id = 'strat_1'"
            ).fetchone()
            assert raw_row is not None
            assert raw_row[0] == '5000.10054321987654321'
            assert isinstance(raw_row[0], str)
            
            logger.info(f"SQLiteDecimal precision verified successfully. Read back: {result_val}")
    finally:
        metadata.drop_all(engine)


def test_concurrent_wal_writes():
    """
    Test 2: Concurrent WAL Writes
    Launches multiple concurrent threads that simultaneously read and write to the
    database (specifically updating `strategy_capital_ledgers` current_nav).
    Verifies that WAL mode and `BEGIN IMMEDIATE` transaction locking prevent
    `sqlite3.OperationalError` (database is locked) and allow all updates to succeed.
    """
    logger.info("Starting test_concurrent_wal_writes")
    
    # Setup parent portfolio and child strategy ledger
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO portfolios (portfolio_id, portfolio_name, portfolio_type, total_budget) "
            "VALUES ('p1', 'Test Portfolio', 'GROWTH', 100000.0)"
        )
        conn.exec_driver_sql(
            "INSERT INTO strategy_capital_ledgers (strategy_id, portfolio_id, strategy_type, starting_capital, current_nav, high_water_mark) "
            "VALUES ('s1', 'p1', 'IRON_CONDOR', 10000.0, 10000.0, 10000.0)"
        )

    num_threads = 8
    num_iterations = 10
    errors_list = []
    
    def worker(thread_name):
        for i in range(num_iterations):
            try:
                # Use engine.begin() which triggers BEGIN IMMEDIATE
                with engine.begin() as conn:
                    # Read current NAV
                    res = conn.exec_driver_sql(
                        "SELECT current_nav FROM strategy_capital_ledgers WHERE strategy_id = 's1'"
                    ).fetchone()
                    current_nav = Decimal(str(res[0]))
                    
                    # Increment current NAV
                    new_nav = current_nav + Decimal('1.0000')
                    
                    # Simulate a brief processing delay to increase contention
                    time.sleep(0.01)
                    
                    # Write updated NAV back
                    conn.exec_driver_sql(
                        "UPDATE strategy_capital_ledgers SET current_nav = ? WHERE strategy_id = 's1'",
                        (str(new_nav),)
                    )
                logger.debug(f"{thread_name} successfully updated NAV to {new_nav}")
            except Exception as e:
                logger.error(f"{thread_name} failed on iteration {i}: {str(e)}")
                errors_list.append(e)

    threads = []
    for t_idx in range(num_threads):
        t = threading.Thread(target=worker, args=(f"Thread-{t_idx}",), name=f"Thread-{t_idx}")
        threads.append(t)
        t.start()

    for t in threads:
        t.join()

    # Ensure no sqlite3.OperationalError or other exceptions were raised
    assert len(errors_list) == 0, f"Encountered {len(errors_list)} errors during concurrent updates: {errors_list}"
    
    # Verify final NAV is exactly updated (10000 + 8 * 10 = 10080)
    with engine.connect() as conn:
        res = conn.exec_driver_sql(
            "SELECT current_nav FROM strategy_capital_ledgers WHERE strategy_id = 's1'"
        ).fetchone()
        final_nav = Decimal(str(res[0]))
        assert final_nav == Decimal('10080.0000'), f"Expected final NAV to be 10080.0000, got {final_nav}"
        
        # Verify WAL mode is indeed active
        wal_check = conn.exec_driver_sql("PRAGMA journal_mode").fetchone()
        assert wal_check[0].lower() == "wal", f"Expected WAL mode, got {wal_check[0]}"

    logger.info("Concurrent WAL writes test passed without errors or deadlocks.")


def test_brihaspati_systemic_breaker():
    """
    Test 3: Brihaspati Systemic Breaker
    Populates strategy ledgers with mock data reflecting an aggregate drawdown of >= 15%.
    Executes check_systemic_breaker and asserts that the database state for SYSTEM_STATUS
    updates to HALTED_SYSTEMIC_DRAWDOWN.
    """
    logger.info("Starting test_brihaspati_systemic_breaker")
    
    # 1. Setup a portfolio and multiple strategies with < 15% drawdown (negative case)
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO portfolios (portfolio_id, portfolio_name, portfolio_type, total_budget) "
            "VALUES ('p1', 'Breaker Portfolio', 'GROWTH', 100000.0)"
        )
        # Strat 1: HWM=5000, NAV=4800 (4% drawdown)
        conn.exec_driver_sql(
            "INSERT INTO strategy_capital_ledgers (strategy_id, portfolio_id, strategy_type, starting_capital, current_nav, high_water_mark) "
            "VALUES ('s1', 'p1', 'IRON_CONDOR', 5000.0, 4800.0, 5000.0)"
        )
        # Strat 2: HWM=5000, NAV=4700 (6% drawdown)
        conn.exec_driver_sql(
            "INSERT INTO strategy_capital_ledgers (strategy_id, portfolio_id, strategy_type, starting_capital, current_nav, high_water_mark) "
            "VALUES ('s2', 'p1', 'SHORT_STRANGLE', 5000.0, 4700.0, 5000.0)"
        )
        # Total NAV = 9500, Total HWM = 10000 (5% drawdown)

    # Verify systemic breaker does not trigger for 5% drawdown
    assert check_systemic_breaker(engine_context) is False
    
    with engine.connect() as conn:
        status = conn.exec_driver_sql(
            "SELECT key_value FROM betavault_system_state WHERE key_name = 'SYSTEM_STATUS'"
        ).fetchone()
        assert status[0] == 'ACTIVE'

    # 2. Update strategies to exceed 15% drawdown (positive case)
    # Total HWM = 10000, Total NAV = 8000 (20% drawdown)
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "UPDATE strategy_capital_ledgers SET current_nav = 4000.0 WHERE strategy_id = 's1'"
        )
        conn.exec_driver_sql(
            "UPDATE strategy_capital_ledgers SET current_nav = 4000.0 WHERE strategy_id = 's2'"
        )

    # Verify systemic breaker triggers for 20% drawdown
    assert check_systemic_breaker(engine_context) is True
    
    with engine.connect() as conn:
        status = conn.exec_driver_sql(
            "SELECT key_value FROM betavault_system_state WHERE key_name = 'SYSTEM_STATUS'"
        ).fetchone()
        assert status[0] == 'HALTED_SYSTEMIC_DRAWDOWN'

    # Subsequent calls should still return True as it is already halted
    assert check_systemic_breaker(engine_context) is True
    
    logger.info("Brihaspati systemic breaker verified successfully.")


def test_ticker_eligibility_validation():
    """
    Test 4: Ticker Eligibility Validation
    Verifies that validate_ticker_eligibility behaves correctly under different modes:
    - OPEN mode (all tickers whitelisted).
    - SPECIFIC mode (only whitelisted tickers allowed, non-whitelisted rejected).
    """
    logger.info("Starting test_ticker_eligibility_validation")
    
    # 1. Setup portfolios and configs
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO portfolios (portfolio_id, portfolio_name, portfolio_type, total_budget) "
            "VALUES ('p_open', 'Open Portfolio', 'GROWTH', 100000.0)"
        )
        conn.exec_driver_sql(
            "INSERT INTO portfolio_ticker_configs (portfolio_id, ticker_mode, allowed_tickers) "
            "VALUES ('p_open', 'OPEN', '')"
        )
        
        conn.exec_driver_sql(
            "INSERT INTO portfolios (portfolio_id, portfolio_name, portfolio_type, total_budget) "
            "VALUES ('p_specific', 'Specific Portfolio', 'GROWTH', 100000.0)"
        )
        conn.exec_driver_sql(
            "INSERT INTO portfolio_ticker_configs (portfolio_id, ticker_mode, allowed_tickers) "
            "VALUES ('p_specific', 'SPECIFIC', 'AAPL, MSFT, GOOG')"
        )
        
        conn.exec_driver_sql(
            "INSERT INTO portfolios (portfolio_id, portfolio_name, portfolio_type, total_budget) "
            "VALUES ('p_default', 'Default Portfolio', 'GROWTH', 100000.0)"
        )
        # Do not insert ticker configuration for p_default to test fallback/default behavior

    # Test cases for p_default (no config, should fallback to OPEN/True)
    assert validate_ticker_eligibility("AAPL", "p_default", engine_context) is True
    assert validate_ticker_eligibility("XYZ", "p_default", engine_context) is True

    # Test cases for p_open (explicit OPEN mode)
    assert validate_ticker_eligibility("AAPL", "p_open", engine_context) is True
    assert validate_ticker_eligibility("XYZ", "p_open", engine_context) is True

    # Test cases for p_specific (SPECIFIC mode whitelist)
    assert validate_ticker_eligibility("AAPL", "p_specific", engine_context) is True
    assert validate_ticker_eligibility("aapl", "p_specific", engine_context) is True  # case-insensitive check
    assert validate_ticker_eligibility("MSFT", "p_specific", engine_context) is True
    assert validate_ticker_eligibility("GOOG", "p_specific", engine_context) is True
    
    assert validate_ticker_eligibility("AMZN", "p_specific", engine_context) is False
    assert validate_ticker_eligibility("XYZ", "p_specific", engine_context) is False

    logger.info("Ticker eligibility validation rules verified successfully.")


def test_foreign_key_constraints_and_cascades():
    """
    Test 5: SQLite Foreign Key and ON DELETE CASCADE Enforcement
    Verifies that:
    1. Foreign keys are enforced (inserting a strategy with a non-existent portfolio fails).
    2. ON DELETE CASCADE works:
       - Deleting a portfolio automatically deletes its portfolio_ticker_configs.
       - Deleting a portfolio automatically deletes its strategy_capital_ledgers.
       - Deleting a strategy automatically deletes its strategy_ledger_entries.
    """
    logger.info("Starting test_foreign_key_constraints_and_cascades")
    
    # 1. Verify Foreign Key constraint enforcement
    from sqlalchemy.exc import IntegrityError
    with pytest.raises(IntegrityError) as exc_info:
        with engine.begin() as conn:
            conn.exec_driver_sql(
                "INSERT INTO strategy_capital_ledgers (strategy_id, portfolio_id, strategy_type, starting_capital, current_nav, high_water_mark) "
                "VALUES ('strat_invalid', 'non_existent_portfolio', 'IRON_CONDOR', 5000.0, 5000.0, 5000.0)"
            )
    assert "FOREIGN KEY constraint failed" in str(exc_info.value)
    logger.info("Foreign key constraint enforcement verified successfully.")
    
    # 2. Setup database with a portfolio, ticker config, strategy ledger, and ledger entries
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO portfolios (portfolio_id, portfolio_name, portfolio_type, total_budget) "
            "VALUES ('p1', 'Test Portfolio', 'GROWTH', 100000.0)"
        )
        conn.exec_driver_sql(
            "INSERT INTO portfolio_ticker_configs (portfolio_id, ticker_mode, allowed_tickers) "
            "VALUES ('p1', 'SPECIFIC', 'AAPL')"
        )
        conn.exec_driver_sql(
            "INSERT INTO strategy_capital_ledgers (strategy_id, portfolio_id, strategy_type, starting_capital, current_nav, high_water_mark) "
            "VALUES ('s1', 'p1', 'IRON_CONDOR', 10000.0, 10000.0, 10000.0)"
        )
        conn.exec_driver_sql(
            "INSERT INTO strategy_ledger_entries (entry_id, strategy_id, record_date, eod_nav, daily_return_pct) "
            "VALUES (1, 's1', '2026-06-19', 10000.0, 0.0)"
        )

    # Verify rows exist
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM portfolios").scalar() == 1
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM portfolio_ticker_configs").scalar() == 1
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM strategy_capital_ledgers").scalar() == 1
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM strategy_ledger_entries").scalar() == 1

    # Delete the portfolio and verify cascades
    with engine.begin() as conn:
        conn.exec_driver_sql("DELETE FROM portfolios WHERE portfolio_id = 'p1'")

    # Verify that cascades cleaned up all child tables
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM portfolios").scalar() == 0
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM portfolio_ticker_configs").scalar() == 0
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM strategy_capital_ledgers").scalar() == 0
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM strategy_ledger_entries").scalar() == 0

    logger.info("ON DELETE CASCADE verification completed successfully.")

