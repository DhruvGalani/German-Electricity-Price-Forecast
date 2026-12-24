"""PostgreSQL storage (free Neon database in production)."""
import pandas as pd
import psycopg

SCHEMA = """
CREATE TABLE IF NOT EXISTS prices (
    ts timestamptz PRIMARY KEY,
    price double precision NOT NULL
);
CREATE TABLE IF NOT EXISTS weather (
    ts timestamptz PRIMARY KEY,
    wind_north double precision, wind_south double precision,
    solar double precision, temperature double precision
);
CREATE TABLE IF NOT EXISTS forecasts (
    ts timestamptz PRIMARY KEY,
    kind text NOT NULL CHECK (kind IN ('live', 'late', 'backtest')),
    forecast double precision NOT NULL,
    yesterday double precision, last_week double precision,
    created_at timestamptz NOT NULL DEFAULT now()
);
"""


def connect(url: str) -> psycopg.Connection:
    # Neon puts a connection pooler in front of Postgres, so no prepared statements
    return psycopg.connect(url, prepare_threshold=None)


def create_tables(conn):
    conn.execute(SCHEMA)
    conn.commit()


def save(conn, table: str, data: pd.DataFrame, overwrite: bool = True):
    """Insert rows. Forecasts are saved with overwrite=False, so they can never
    be changed after the real price is known."""
    if data.empty:
        return
    columns = list(data.columns)
    action = "NOTHING"
    if overwrite:
        action = "UPDATE SET " + ", ".join(f"{c} = EXCLUDED.{c}" for c in columns)
    sql = (f"INSERT INTO {table} (ts, {', '.join(columns)}) "
           f"VALUES ({', '.join(['%s'] * (len(columns) + 1))}) ON CONFLICT (ts) DO {action}")
    clean = data.astype(object).where(data.notna(), None)
    rows = [(ts.to_pydatetime(), *values) for ts, values in zip(data.index, clean.to_numpy().tolist())]
    with conn.cursor() as cursor:
        cursor.executemany(sql, rows)
    conn.commit()


def load(conn, sql: str) -> pd.DataFrame:
    """Run a query whose first column is ts and return it indexed by UTC time."""
    cursor = conn.execute(sql)
    data = pd.DataFrame(cursor.fetchall(), columns=[c.name for c in cursor.description])
    data["ts"] = pd.to_datetime(data["ts"], utc=True)
    return data.set_index("ts").sort_index()
