"""Clean Pump.fun 6H paper bot: fewer, bigger, calmer bets.

Where a sprinter chases every fresh curve, this one waits
for a curve to look boringly real: thirty trades, a full
SOL of real quote reserves, still young. Then one 0.06 SOL
position, out near 1.6x, cut near 0.55x. Cash is a position
too; most coins never qualify, and that is the point.
Paper only, replayed by the harness, no real funds move.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL
STAKE = SOL * 6 // 100         # 0.06 SOL, fewer and bigger
MIN_CAP = SOL // 100
MIN_TRADES = 30                # a real crowd; not a launch party
MIN_REAL_QUOTE = SOL           # a full SOL of real reserves
MAX_AGE_SLOTS = 9000
TAKE_PROFIT_X100 = 160
STOP_LOSS_X100 = 55
SLIPPAGE_BPS = 2500

# Sanity: exits must bracket entry, stake stays small.
assert STOP_LOSS_X100 < 100 < TAKE_PROFIT_X100
assert STAKE * 10 < SOL

first_seen = {}
settled = set()
exiting = set()


def _worth_x100(state, mint, holding):
    curve = state.curves.get(mint)
    if curve is None or curve.virtual_token_reserves <= 0 or holding.cost_lamports <= 0:
        return None
    spot = holding.token_amount * curve.virtual_quote_reserves // curve.virtual_token_reserves
    return spot * 100 // holding.cost_lamports


def on_batch(state, batch):
    caps = state.hello["caps"]
    fee = state.tx_fee_lamports()
    cash = state.free_cash_lamports()
    room = caps["max_open_positions"] - state.committed_position_count()
    orders = []

    for e in batch["events"]:
        if e["event"] == "CreateEvent" and e["mint"] not in first_seen:
            first_seen[e["mint"]] = state.slot

    for mint, holding in list(state.positions.items()):
        if mint in exiting or len(orders) >= caps["max_orders_per_batch"]:
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        worth = _worth_x100(state, mint, holding)
        if worth is None:
            continue
        # Calm also means leaving: a curve still ungraduated after
        # three entry windows is not maturing, it is stuck.
        stale = state.slot - first_seen.get(mint, state.slot) > MAX_AGE_SLOTS * 3
        if worth >= TAKE_PROFIT_X100 or worth <= STOP_LOSS_X100 or stale:
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": holding.token_amount,
                           "max_slippage_bps": SLIPPAGE_BPS})
            exiting.add(mint)

    # Pace entries: at most one new buy per batch, so a single
    # hot slot cannot fill the book with correlated coins.
    bought_this_batch = False
    for mint, born in list(first_seen.items()):
        if bought_this_batch or len(orders) >= caps["max_orders_per_batch"] or room <= 0:
            break
        if mint in settled or mint in state.positions:
            continue
        if state.slot - born > MAX_AGE_SLOTS:
            settled.add(mint)
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            settled.add(mint)
            continue
        if curve.trades < MIN_TRADES or curve.real_quote_reserves < MIN_REAL_QUOTE:
            continue
        cap = state.max_buy_lamports(mint)
        if cap < MIN_CAP:
            continue
        amount = min(cap, STAKE)
        if cash < amount + fee:
            break
        orders.append({"side": "buy", "mint": mint,
                       "quote_lamports": amount,
                       "max_slippage_bps": SLIPPAGE_BPS})
        settled.add(mint)
        bought_this_batch = True
        cash -= amount + fee
        room -= 1
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
