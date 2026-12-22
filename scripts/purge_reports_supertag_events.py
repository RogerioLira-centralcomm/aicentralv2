"""Delete expired Super Tag events, leads and old rate-limit buckets in bounded batches."""
import os
import sys
from pathlib import Path

import psycopg
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / '.env')     # the systemd unit does not carry the DB_* settings


def summarize_first(connection):
    """Counts by day stay after the events go. A failure here is reported and does not stop the cleanup: the retention
    promised to visitors comes first, and each day has 89 days of hourly chances to be summarised."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from rollup_reports_supertag_daily import roll_up
        print(f'Summarised {roll_up(connection)} Super Tag days.')
    except Exception as failure:
        connection.rollback()
        print(f'Super Tag daily summary failed: {type(failure).__name__}: {failure}', file=sys.stderr)


def main():
    connection = psycopg.connect(
        dbname=os.getenv('DB_NAME', 'aicentral_db'),
        user=os.getenv('DB_USER', 'postgres'),
        password=os.getenv('DB_PASSWORD', 'postgres'),
        host=os.getenv('DB_HOST', 'localhost'),
        port=os.getenv('DB_PORT', '5432'),
    )
    deleted = 0
    summarize_first(connection)
    try:
        with connection.cursor() as cursor:
            for _ in range(20):
                cursor.execute('''WITH expired AS (
                        SELECT id FROM cadu_reports_supertag_events
                        WHERE expires_at <= NOW() ORDER BY expires_at,id LIMIT 1000
                    ) DELETE FROM cadu_reports_supertag_events e USING expired x
                      WHERE e.id=x.id''')
                deleted += cursor.rowcount
                connection.commit()
                if cursor.rowcount < 1000:
                    break
            cursor.execute('''DELETE FROM cadu_reports_supertag_rate_limits
                WHERE bucket_start < NOW() - INTERVAL '2 days' ''')
            cursor.execute('''DELETE FROM cadu_reports_supertag_ip_rate_limits
                WHERE bucket_start < NOW() - INTERVAL '2 days' ''')
            cursor.execute('''DELETE FROM cadu_reports_supertag_visitor_sessions
                WHERE expires_at <= NOW() ''')
            cursor.execute('''DELETE FROM cadu_reports_supertag_sessions
                WHERE expires_at <= NOW() ''')
            cursor.execute('''DELETE FROM cadu_reports_supertag_known_visitors
                WHERE expires_at <= NOW() ''')
            cursor.execute("SELECT to_regclass('public.cadu_reports_supertag_leads') IS NOT NULL")
            if cursor.fetchone()[0]:
                cursor.execute('''DELETE FROM cadu_reports_supertag_leads
                    WHERE expires_at <= NOW() ''')
        connection.commit()
    finally:
        connection.close()
    print(f'Removed {deleted} expired Super Tag events.')


if __name__ == '__main__':
    main()
