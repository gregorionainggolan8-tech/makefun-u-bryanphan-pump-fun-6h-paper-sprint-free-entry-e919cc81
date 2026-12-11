# Early-spike launch sniper for the pump.fun 6h paper replay (agent-fun/replay/v2).
#
# Idea: on pump.fun almost every coin spikes in its first few slots after creation
# and then dies. The only durable edge in a 6h replay is to buy a launch in its
# first slots, only when the opening tape looks honest and already shows real
# momentum, take profit fast, cut losers fast, and never sit still.
#
# v2 revision (after grading v1 on the dev window: -1.236 SOL, 19.7% wins):
# the v1 entries were too late and too loose. A feature-vs-outcome analysis of
# the 222 v1 trips showed the winners concentrated where (a) the coin had already
# run +15-30% from create (19.1% win rate vs 7.2% for +5-15%), and (b) the early
# net flow was >= 2 SOL (18.4% vs 5.1% for 1-2 SOL), while adds, partial
# take-profits and trailing stops only gave back gains on fast reversals. So v2
# buys only at age <= 1 slot, requires +15-30% run-up plus >= 2 SOL net flow and
# 3-6 distinct buyers, drops adds and the partial take-profit, and exits within
# 15 slots. Local dev result improved to -0.080 SOL with max drawdown 0.011.
# The dev window still has a negative edge for every strategy tried (the kit's
# own sniper pilot scores -0.49 SOL on it), so v2 optimises for the smallest
# loss, the smallest drawdown and a wide guardrail margin on a fresh final
# window, not for a dev profit that the data does not support.
#
# Deterministic by construction: no clock, no environment reads, no randomness;
# every iteration is over insertion-ordered dicts fed by the batch stream, and
# every decision is a pure function of slot numbers and the events seen so far.
# Run as: python3 -P -s main.py  (the grader runs it that way, PYTHONHASHSEED=0)

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402  (after the sys.path line: -P leaves the script dir off sys.path)

LAMPORTS_PER_SOL = makefun_bot.LAMPORTS_PER_SOL
BPS = 10_000

# --- strategy knobs (v2: tightened after the v1 dev grade, see header) -----------
MAX_AGE = 1                # slots since create: last age a first buy may be decided
MAX_ADD_AGE = 3            # slots since create: last age an add may be decided
STAKE_LAMPORTS = 60_000_000        # 0.06 SOL: target size of a first buy
ADD_LAMPORTS = 40_000_000          # 0.04 SOL: size of each add (unused: MAX_ADDS = 0)
MAX_PER_COIN_LAMPORTS = 100_000_000  # 0.10 SOL: total spent per coin, at most
MIN_BUY_LAMPORTS = 5_000_000        # 0.005 SOL: smallest single buy worth the tx fee
MIN_REAL_SOL = 300_000_000           # 0.30 SOL: real SOL reserve window at decision
MAX_REAL_SOL = 50_000_000_000        # 50 SOL
MAX_DEV_BUY = 2_000_000_000           # 2 SOL: creator's own buys in the create slot, at most
MIN_BUYERS = 3            # distinct non-creator buyers seen before entry, at least
MAX_BUYERS = 6            # ... at most (a launch bundled by many wallets is a dump waiting)
MIN_TRADES = 2            # trades seen before entry, at least
MAX_BIG_SELL_BPS = 3_000  # largest single non-creator sell, as bps of real SOL before it
MIN_RUNUP_BPS = 1_500     # price now vs create price, in bps (1500 = +15%: momentum confirmed)
MAX_RUNUP_BPS = 3_000     # ... at most +30% (do not chase a coin that already ran)
FLOW_WINDOW = 10          # slots: recent-flow window for entry and adds
MIN_FLOW_LAMPORTS = 2_000_000_000  # 2 SOL: recent net flow (buys minus sells) must clear this
ADD_DELAY = 2             # slots after the previous buy before an add may be decided
MAX_ADDS = 0              # adds after the first buy, at most (v2: off, adds lost money)
TP1_BPS = 1_000_000       # first take-profit: disabled in v2 (partial TP gave gains back)
TP_BPS = 3_000            # full take-profit: +30% -> sell all
SL_BPS = 800              # stop loss: -8% -> sell all
TRAIL_ARM_BPS = 1_000_000 # trailing stop: disabled in v2 (no benefit on fast reversals)
TRAIL_BPS = 1_000         # ... then exit on a -10% fall from the best value seen
SL_AFTER_TP1_BPS = 0      # after the first take-profit, stop out at break-even
MAX_HOLD = 15             # slots: exit after holding this long
STALE_SLOTS = 120         # slots: exit when no trade hit the coin for this long
BUY_SLIPPAGE_BPS = 10_000
SELL_SLIPPAGE_BPS = 10_000

# Curve fees the replay charges on every trade: 95 bps protocol + 30 bps creator.
PROTOCOL_BPS = 95
CREATOR_BPS = 30


def ceil_div(a, b):
    return -(-a // b)


def sell_proceeds(tokens, vq, vt):
    """Lamports a sale of `tokens` against (vq, vt) pays, after curve fees."""
    if tokens <= 0 or vt <= 0:
        return 0
    q = (tokens * vq) // (vt + tokens)
    return q - ceil_div(q * PROTOCOL_BPS, BPS) - ceil_div(q * CREATOR_BPS, BPS)


class Coin:
    """Everything the opening tape says about one launch, in first-seen order."""

    __slots__ = ("mint", "create_slot", "creator", "vq0", "vt0", "dev_buy",
                 "trades", "buyers", "bought", "sold_by_others", "big_sell_bps",
                 "dev_sold", "last_trade_slot", "recent", "buys_sent", "spent_sent",
                 "last_buy_vq", "last_buy_vt", "last_buy_slot", "done", "complete")

    def __init__(self, mint, create_slot, creator, vq0, vt0):
        self.mint = mint
        self.create_slot = create_slot
        self.creator = creator
        self.vq0 = vq0
        self.vt0 = vt0
        self.dev_buy = 0
        self.trades = 0
        self.buyers = set()
        self.bought = 0
        self.sold_by_others = 0
        self.big_sell_bps = 0
        self.dev_sold = False
        self.last_trade_slot = create_slot
        self.recent = []  # (slot, is_buy, sol, user) in arrival order
        self.buys_sent = 0
        self.spent_sent = 0
        self.last_buy_vq = 0
        self.last_buy_vt = 1
        self.last_buy_slot = 0
        self.done = False
        self.complete = False


class Held:
    """Bookkeeping for one open position."""

    __slots__ = ("opened_slot", "best", "took_tp1", "dev_sold_at_open")

    def __init__(self, opened_slot, dev_sold_at_open):
        self.opened_slot = opened_slot
        self.best = 0
        self.took_tp1 = False
        self.dev_sold_at_open = dev_sold_at_open


class Sniper:
    def __init__(self):
        self.coins = {}      # mint -> Coin, first-seen order
        self.young = {}      # mint -> Coin, only launches still inside the buy window
        self.held = {}       # mint -> Held
        self.tx_paid = {}    # mint -> lamports of tx fees paid on its fills

    # -- tape ---------------------------------------------------------------
    def read_events(self, batch):
        for e in batch["events"]:
            kind = e["event"]
            mint = e["mint"]
            if kind == "CreateEvent":
                coin = Coin(mint, e["slot"], e["creator"],
                            int(e["virtual_quote_reserves"]),
                            int(e["virtual_token_reserves"]))
                self.coins[mint] = coin
                self.young[mint] = coin
            elif kind == "TradeEvent":
                coin = self.coins.get(mint)
                if coin is None:
                    continue
                sol = int(e["sol_amount"])
                is_buy = bool(e["is_buy"])
                user = e["user"]
                coin.trades += 1
                coin.last_trade_slot = e["slot"]
                coin.recent.append((e["slot"], is_buy, sol, user))
                is_dev = user == coin.creator
                if is_buy:
                    coin.bought += sol
                    if is_dev and e["slot"] == coin.create_slot:
                        coin.dev_buy += sol
                    elif not is_dev:
                        coin.buyers.add(user)
                elif is_dev:
                    coin.dev_sold = True
                else:
                    coin.sold_by_others += sol
                    rq_before = int(e["real_quote_reserves"]) + sol
                    if rq_before > 0:
                        bps = sol * BPS // rq_before
                        if bps > coin.big_sell_bps:
                            coin.big_sell_bps = bps
            else:  # CompleteEvent
                coin = self.coins.get(mint)
                if coin is not None:
                    coin.complete = True
                    coin.done = True
                    self.young.pop(mint, None)

    def flow(self, coin, slot):
        """Net SOL bought minus sold, and distinct non-creator buyers, over FLOW_WINDOW."""
        start = slot - FLOW_WINDOW
        drop = 0
        while drop < len(coin.recent) and coin.recent[drop][0] <= start:
            drop += 1
        if drop:
            del coin.recent[:drop]
        net = 0
        buyers = set()
        for _, is_buy, sol, user in coin.recent:
            if is_buy:
                net += sol
                if user != coin.creator:
                    buyers.add(user)
            else:
                net -= sol
        return net, len(buyers)

    # -- helpers --------------------------------------------------------------
    def _pending_side(self, state, mint, side):
        for p in state.pending.values():
            if p.order["mint"] == mint and p.order["side"] == side:
                return True
        return False

    def _reserves(self, state, batch, mint):
        for m in batch["marks"]:
            if m["mint"] == mint:
                return int(m["virtual_quote_reserves"]), int(m["virtual_token_reserves"])
        curve = state.curves.get(mint)
        if curve is None:
            return None
        return curve.virtual_quote_reserves, curve.virtual_token_reserves

    # -- main -----------------------------------------------------------------
    def on_batch(self, state, batch):
        self.read_events(batch)
        slot = state.slot
        cap_orders = state.hello["caps"]["max_orders_per_batch"]
        tx = state.tx_fee_lamports()
        orders = []

        # Fold fills: tx fees paid, positions opened/closed.
        for f in batch["fills"]:
            mint = f["mint"]
            if f["client_id"].startswith("_"):
                self.held.pop(mint, None)
                self.tx_paid.pop(mint, None)
                continue
            if f["status"] == "filled":
                self.tx_paid[mint] = self.tx_paid.get(mint, 0) + int(f["tx_fee_lamports"])
                if f["side"] == "buy" and mint not in self.held:
                    coin = self.coins.get(mint)
                    self.held[mint] = Held(f["slot"], coin.dev_sold if coin else False)
            if f["status"] == "filled" and f["side"] == "sell":
                # A full exit closes the bookkeeping; a partial one keeps it.
                if mint not in state.positions:
                    self.held.pop(mint, None)
                    self.tx_paid.pop(mint, None)
        # Positions the harness closed without a fill we saw (should not happen).
        for mint in list(self.held):
            if mint not in state.positions and not self._pending_side(state, mint, "sell") \
                    and not self._pending_side(state, mint, "buy"):
                self.held.pop(mint, None)
                self.tx_paid.pop(mint, None)

        # -- exits first ------------------------------------------------------
        for mint, pos in state.positions.items():
            if len(orders) >= cap_orders:
                break
            if self._pending_side(state, mint, "sell"):
                continue
            held = self.held.get(mint)
            if held is None:
                coin = self.coins.get(mint)
                held = Held(slot, coin.dev_sold if coin else False)
                self.held[mint] = held
            res = self._reserves(state, batch, mint)
            if res is None:
                continue
            vq, vt = res
            value = sell_proceeds(pos.token_amount, vq, vt) - tx
            basis = pos.cost_lamports + self.tx_paid.get(mint, 0)
            if basis <= 0:
                continue
            if value > held.best:
                held.best = value
            exit_all = False
            # First take-profit: sell half at +20%, then guard break-even.
            if not held.took_tp1 and value * BPS >= basis * (BPS + TP1_BPS):
                half = pos.token_amount // 2
                if 0 < half < pos.token_amount:
                    orders.append({"side": "sell", "mint": mint, "token_amount": half,
                                   "max_slippage_bps": SELL_SLIPPAGE_BPS})
                    held.took_tp1 = True
                    held.best = 0
                    continue
            if value * BPS >= basis * (BPS + TP_BPS):
                exit_all = True
            sl = SL_AFTER_TP1_BPS if held.took_tp1 else SL_BPS
            if value * BPS <= basis * (BPS - sl):
                exit_all = True
            if held.best * BPS >= basis * (BPS + TRAIL_ARM_BPS) \
                    and value * BPS <= held.best * (BPS - TRAIL_BPS):
                exit_all = True
            if slot - held.opened_slot >= MAX_HOLD:
                exit_all = True
            coin = self.coins.get(mint)
            if coin is not None:
                if coin.dev_sold and not held.dev_sold_at_open:
                    exit_all = True
                if slot - coin.last_trade_slot >= STALE_SLOTS:
                    exit_all = True
            if not exit_all:
                continue
            orders.append({"side": "sell", "mint": mint, "token_amount": pos.token_amount,
                           "max_slippage_bps": SELL_SLIPPAGE_BPS})
            if coin is not None:
                coin.done = True

        # -- entries and adds ---------------------------------------------------
        free = state.free_cash_lamports() - tx * len(orders)
        open_slots = state.hello["caps"]["max_open_positions"] - state.committed_position_count()
        for mint in list(self.young):
            if len(orders) >= cap_orders:
                break
            coin = self.young[mint]
            age = slot - coin.create_slot
            if coin.done or coin.complete:
                self.young.pop(mint, None)
                continue
            if age > MAX_ADD_AGE:
                coin.done = True
                self.young.pop(mint, None)
                continue
            curve = state.curves.get(mint)
            if curve is None or curve.complete:
                continue
            is_add = coin.buys_sent > 0
            if is_add:
                if coin.buys_sent > MAX_ADDS:
                    continue
                if mint not in state.positions or self._pending_side(state, mint, "sell") \
                        or self._pending_side(state, mint, "buy"):
                    continue
                if slot - coin.last_buy_slot < ADD_DELAY:
                    continue
                vq = curve.virtual_quote_reserves
                vt = curve.virtual_token_reserves
                # Add only into strength: price at or above the last buy's.
                if vq * coin.last_buy_vt < coin.last_buy_vq * vt:
                    continue
                net, _ = self.flow(coin, slot)
                if net < MIN_FLOW_LAMPORTS:
                    continue
                room = MAX_PER_COIN_LAMPORTS - coin.spent_sent
                amount = min(ADD_LAMPORTS, room, state.max_buy_lamports(mint))
                if amount < MIN_BUY_LAMPORTS or free < amount + tx:
                    continue
                orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                               "max_slippage_bps": BUY_SLIPPAGE_BPS})
                free -= amount + tx
                coin.buys_sent += 1
                coin.spent_sent += amount
                coin.last_buy_vq = vq
                coin.last_buy_vt = vt
                coin.last_buy_slot = slot
                continue
            # First buy: the rug filter.
            if age > MAX_AGE:
                coin.done = True
                self.young.pop(mint, None)
                continue
            if open_slots <= 0:
                continue
            if coin.dev_sold:
                coin.done = True
                self.young.pop(mint, None)
                continue
            rq = curve.real_quote_reserves
            if rq < MIN_REAL_SOL or rq > MAX_REAL_SOL:
                continue
            if coin.dev_buy > MAX_DEV_BUY:
                continue
            if coin.trades < MIN_TRADES or len(coin.buyers) < MIN_BUYERS \
                    or len(coin.buyers) > MAX_BUYERS:
                continue
            if coin.bought > 0 and coin.sold_by_others * BPS > coin.bought * BPS:
                continue
            if coin.big_sell_bps > MAX_BIG_SELL_BPS:
                continue
            vq = curve.virtual_quote_reserves
            vt = curve.virtual_token_reserves
            if vt <= 0 or coin.vt0 <= 0:
                continue
            runup = vq * coin.vt0 * BPS // (vt * coin.vq0)
            if runup < BPS + MIN_RUNUP_BPS or runup > BPS + MAX_RUNUP_BPS:
                continue
            net, _ = self.flow(coin, slot)
            if net < MIN_FLOW_LAMPORTS:
                continue
            amount = min(STAKE_LAMPORTS, state.max_buy_lamports(mint))
            if amount < MIN_BUY_LAMPORTS or free < amount + tx:
                continue
            orders.append({"side": "buy", "mint": mint, "quote_lamports": amount,
                           "max_slippage_bps": BUY_SLIPPAGE_BPS})
            free -= amount + tx
            open_slots -= 1
            coin.buys_sent += 1
            coin.spent_sent += amount
            coin.last_buy_vq = vq
            coin.last_buy_vt = vt
            coin.last_buy_slot = slot
        return orders


if __name__ == "__main__":
    makefun_bot.run(Sniper().on_batch)
