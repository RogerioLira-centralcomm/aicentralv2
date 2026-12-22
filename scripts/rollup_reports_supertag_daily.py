"""Write the permanent daily summary of every Super Tag site (counts only). Safe to run again: known days are skipped."""
import os
import sys
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def roll_up(connection):
    """Days written, on a connection whose rows come as tuples or dicts. Commits site by site."""
    from aicentralv2.cadu_connect.reports_forecast_data import roll_up_all

    def rows(sql, params=()):
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(sql, params)
            return cursor.fetchall() if cursor.description else []
    return roll_up_all(rows, connection.commit, connection.rollback)


def main():
    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env')
    connection = psycopg.connect(dbname=os.getenv('DB_NAME', 'aicentral_db'), user=os.getenv('DB_USER', 'postgres'),
                                 password=os.getenv('DB_PASSWORD', 'postgres'), host=os.getenv('DB_HOST', 'localhost'), port=os.getenv('DB_PORT', '5432'))
    try:
        print(f'{roll_up(connection)} dias resumidos.')
    finally:
        connection.close()


if __name__ == '__main__':
    main()
