"""Read historical baselines and size a user-randomized bundle recommendation test."""
import argparse
from math import ceil, sqrt
from pathlib import Path
from statistics import NormalDist

import duckdb


DATABASE = Path(__file__).resolve().parents[1] / 'data/processed/retail.duckdb'


def users_per_arm(p0, relative_mde=0.05, alpha=0.05, power=0.8):
    """Two-sided normal approximation for two independent rates, equal allocation."""
    p1 = p0 * (1 + relative_mde)
    if not 0 < p0 < p1 < 1:
        raise ValueError('Expected 0 < baseline < target < 1')
    pooled = (p0 + p1) / 2
    z_alpha = NormalDist().inv_cdf(1 - alpha / 2)
    z_power = NormalDist().inv_cdf(power)
    noise = z_alpha * sqrt(2 * pooled * (1 - pooled))
    noise += z_power * sqrt(p0 * (1 - p0) + p1 * (1 - p1))
    return ceil((noise / (p1 - p0)) ** 2)


def baselines(db):
    db.execute("""
        CREATE TEMP VIEW study_orders AS
        SELECT o.* FROM order_summary o, settings s
        WHERE o.month >= s.analysis_start::DATE AND o.month < s.complete_end_exclusive::DATE
    """)
    days, = db.execute("""
        SELECT complete_end_exclusive::DATE - analysis_start::DATE FROM settings
    """).fetchone()
    orders, aov, sd = db.execute("""
        SELECT count(*), avg(amount), stddev_samp(amount) FROM study_orders
    """).fetchone()
    print(f'{orders:,} positive merchandise orders / {days} days = {orders/days:.2f}/day')
    print(f'Gross positive AOV GBP {aov:.2f}, sample SD GBP {sd:.2f}')
    repurchase = db.execute("""
        WITH days AS (
            SELECT DISTINCT customer_id, order_ts::DATE AS day FROM study_orders
            WHERE customer_id IS NOT NULL
        ), visits AS (
            SELECT day, lead(day) OVER w AS next_day, row_number() OVER w AS seq FROM days
            WINDOW w AS (PARTITION BY customer_id ORDER BY day)
        )
        SELECT horizon, count(*) AS mature, count_if(next_day <= day + horizon) AS returning
        FROM visits, (VALUES (30), (60), (90)) h(horizon), settings s
        WHERE seq = 1 AND day + horizon < s.complete_end_exclusive::DATE
        GROUP BY horizon ORDER BY horizon
    """).fetchall()
    for horizon, mature, returning in repurchase:
        print(f'{horizon}d repeat: {returning:,}/{mature:,} = {returning/mature:.2%}')
    anchor, joint, buyers, both_first = db.execute("""
        WITH baskets AS (
            SELECT o.order_key, o.order_ts, o.customer_id,
                   bool_or(l.stock_code = '85099B') AS has_b
            FROM study_orders o JOIN purchase_lines l USING (order_key)
            GROUP BY o.order_key, o.order_ts, o.customer_id
            HAVING bool_or(l.stock_code = '22386')
        ), ranked AS (
            SELECT *, row_number() OVER
                (PARTITION BY customer_id ORDER BY order_ts, order_key) AS seq FROM baskets
        )
        SELECT count(*), count_if(has_b),
               count_if(customer_id IS NOT NULL AND seq = 1),
               count_if(customer_id IS NOT NULL AND seq = 1 AND has_b) FROM ranked
    """).fetchone()
    print(f'All anchor baskets: {joint:,}/{anchor:,} = {joint/anchor:.2%} with B')
    print(f'First anchor basket per identified buyer: {both_first}/{buyers} = {both_first/buyers:.2%} with B')
    print(f'Historical proxy throughput: {buyers}/{days} = {buyers/days:.4f} buyers/day before sampling')
    return both_first / buyers, buyers / days


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=float, help='control rate per first eligible user')
    parser.add_argument('--daily-eligible', type=float, help='new eligible users/day before rollout sampling')
    parser.add_argument('--traffic', type=float, default=0.10, help='total share across BOTH arms')
    args = parser.parse_args()
    with duckdb.connect(str(DATABASE), read_only=True) as db:
        proxy_p, proxy_daily = baselines(db)
    p0 = proxy_p if args.baseline is None else args.baseline
    daily = proxy_daily if args.daily_eligible is None else args.daily_eligible
    if not (0 < args.traffic <= 1 and daily > 0):
        parser.error('Require positive daily volume and traffic share in (0, 1]')
    n = users_per_arm(p0)
    days = ceil(2 * n / (daily * args.traffic))
    print(f'Planning rate {p0:.4%} -> {p0*1.05:.4%}, {n:,}/arm, {2*n:,} total; '
          f'{daily:.4f} eligible/day x {args.traffic:.0%} = {days:,} recruitment days')
    print(f'For 28-day recruitment at this traffic share: at least '
          f'{ceil(2*n/(28*args.traffic)):,} new eligible users/day before sampling')


if __name__ == '__main__':
    main()
