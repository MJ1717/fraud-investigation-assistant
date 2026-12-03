"""Initialize the local Compose database. Private data resets require an explicit flag."""
import argparse
import os
from pathlib import Path

from dotenv import load_dotenv
from psycopg.conninfo import make_conninfo

from apps.api.db.storage import migrate


def database_dsn():
    if url := os.getenv("DATABASE_URL"):
        return make_conninfo(url, connect_timeout=3)
    return make_conninfo(host="127.0.0.1", port=55432, dbname=os.environ["POSTGRES_DB"],
                         user=os.environ["POSTGRES_USER"], password=os.environ["POSTGRES_PASSWORD"],
                         connect_timeout=3)


if __name__ == "__main__":
    load_dotenv(Path(__file__).resolve().parents[3] / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reset-private", action="store_true",
                        help="Discard the four project tables if private-run storage is detected.")
    migrate(database_dsn(), reset_private=parser.parse_args().reset_private)
