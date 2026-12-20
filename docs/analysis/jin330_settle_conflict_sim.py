"""
JIN-330 D4: Monte Carlo estimate of TransactionConflict exposure once a reservation settle is a
TransactWriteItems on the tenant row. Standard library only; no AWS call. Run:

    python3 docs/analysis/jin330_settle_conflict_sim.py

Model (assumptions; moto simulates none of this and nothing here was measured against DynamoDB):

- A committing transaction holds the tenant item for ``hold`` seconds from its arrival (default 20 ms;
  10 ms and 50 ms are also shown). Nothing else holds the item: plain writes and cancelled transactions
  are instantaneous.
- An attempt that arrives while the item is held loses at once (later arrival loses; TransactionConflict,
  nothing written). A plain write that arrives while the item is held is rejected, not queued.
- After a loss: sleep ``uniform(0.02, 0.08) * 2**i`` (i = conflicts so far), then try again, as
  ``tenant_store._conflict_backoff``; no sleep after the last attempt. Settle budget: 6 attempts
  (``SETTLE_ATTEMPTS``) in scenario 1 (3 and 2 are also shown); 3 (``SWEEP_SETTLE_ATTEMPTS``, the
  request-path sweep) in scenario 2. The upload-url reserve keeps ``retry_on_conflict``'s 4.
- Network time between the client and DynamoDB is ignored (it only shifts arrivals).

Scenario 1 (``burst``): N settles of distinct keys on one tenant arrive within ``spread`` seconds (0 =
all at the same instant, the worst case). Reported: P(a given settle spends its budget: StorageBusyError),
P(at least one of the N does), mean attempts, p99 latency of the slowest.

Scenario 2 (``reserve``): one request-path sweep of 10 sequential settles (settle budget 3, as
``upload_reservations.SWEEP_SETTLE_ATTEMPTS``), each followed by ``gap`` seconds of other work (S3 HEAD,
two strongly consistent GetItems, the next row), and one upload-url reserve arriving at a uniformly random
time during it. Reported: P(the reserve answers 503).
"""

from __future__ import annotations

import heapq
import random
import statistics


SWEEP_SETTLE_BUDGET = 3   # upload_reservations.SWEEP_SETTLE_ATTEMPTS: the request-path sweep's settle budget


def backoff(rng: random.Random, i: int) -> float:
    return rng.uniform(0.02, 0.08) * (2 ** i)


def burst(n: int, budget: int, hold: float, spread: float, rng: random.Random) -> tuple[list[bool], list[int], float]:
    """One trial: per settle (busy?, attempts), and the finish time of the slowest."""
    events = [(rng.uniform(0, spread), k, 0) for k in range(n)]   # (arrival, settle, conflicts so far)
    heapq.heapify(events)
    held_until = -1.0
    busy, attempts, done_at = [False] * n, [0] * n, [0.0] * n
    while events:
        t, k, i = heapq.heappop(events)
        attempts[k] += 1
        if t < held_until:                       # the item is held: this later arrival loses
            if attempts[k] >= budget:
                busy[k], done_at[k] = True, t
            else:
                heapq.heappush(events, (t + backoff(rng, i), k, i + 1))
            continue
        held_until = t + hold                    # commit
        done_at[k] = t + hold
    return busy, attempts, max(done_at)


def reserve_vs_sweep(hold: float, gap: float, rng: random.Random, settles: int = 10,
                     settle_budget: int = 6, reserve_budget: int = 4) -> bool:
    """One trial: True if the reserve spends its 4 attempts (503). Settles run one after another (a sweep
    is sequential); a settle that loses retries with backoff within its own budget."""
    # Build the sweep's hold intervals, letting the reserve's own commit (if any) push settles back.
    span = settles * (hold + gap)
    r_t, r_i, r_attempts = rng.uniform(0, span), 0, 0
    r_hold: tuple[float, float] | None = None
    t, s_left, s_i, s_attempts = 0.0, settles, 0, 0
    holds: list[tuple[float, float]] = []
    while True:
        # next event: the sweep's next settle attempt at t, or the reserve's next attempt at r_t
        if r_hold is None and r_attempts < reserve_budget and (s_left == 0 or r_t <= t):
            r_attempts += 1
            if any(a <= r_t < b for a, b in holds):
                if r_attempts >= reserve_budget:
                    return True
                r_t += backoff(rng, r_i)
                r_i += 1
                continue
            r_hold = (r_t, r_t + hold)
            continue
        if s_left == 0:
            return False
        s_attempts += 1
        if r_hold and r_hold[0] <= t < r_hold[1]:
            if s_attempts >= settle_budget:     # busy: deferred, the sweep stops (stop_on_failure)
                s_left = 0
                continue
            t += backoff(rng, s_i)
            s_i += 1
            continue
        holds.append((t, t + hold))
        t += hold + gap
        s_left, s_i, s_attempts = s_left - 1, 0, 0


def main(trials: int = 20000, seed: int = 330) -> None:
    rng = random.Random(seed)
    print("Scenario 1: N concurrent settles on one tenant row (later arrival loses, budget per settle)")
    print(f"{'hold':>6} {'spread':>7} {'N':>3} {'budget':>6} {'P(settle busy)':>15} {'P(any busy)':>12} "
          f"{'mean att.':>9} {'p99 slowest s':>13}")
    for hold in (0.010, 0.020, 0.050):
        for spread in (0.0, 0.1):
            for n in (2, 5, 10, 20):
                for budget in (6, 3, 2):
                    per, anyb, att, slow = 0, 0, [], []
                    for _ in range(trials // 4):
                        busy, attempts, finish = burst(n, budget, hold, spread, rng)
                        per += sum(busy)
                        anyb += any(busy)
                        att.append(statistics.mean(attempts))
                        slow.append(finish)
                    k = trials // 4
                    slow.sort()
                    print(f"{hold*1000:>4.0f}ms {spread:>6.1f}s {n:>3} {budget:>6} {per/(k*n):>15.5f} {anyb/k:>12.5f} "
                          f"{statistics.mean(att):>9.2f} {slow[int(0.99*k)]:>13.3f}")
    print()
    print(f"Scenario 2: one upload-url reserve during a request-path sweep of 10 settles "
          f"(settle budget {SWEEP_SETTLE_BUDGET}, reserve budget 4)")
    print(f"{'hold':>6} {'gap':>6} {'P(reserve 503)':>15}")
    for hold in (0.010, 0.020, 0.050):
        for gap in (0.0, 0.030, 0.060):
            hits = sum(reserve_vs_sweep(hold, gap, rng, settle_budget=SWEEP_SETTLE_BUDGET) for _ in range(trials))
            print(f"{hold*1000:>4.0f}ms {gap*1000:>4.0f}ms {hits/trials:>15.6f}")


if __name__ == "__main__":
    main()
