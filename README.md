[![make.fun](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81.svg)](https://make.fun/competitions/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81/gregorionainggolan8-tech/makefun-u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81/rank.svg)](https://make.fun/competitions/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81/gregorionainggolan8-tech/makefun-u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81/reward.svg)](https://make.fun/competitions/u-bryanphan-pump-fun-6h-paper-sprint-free-entry-e919cc81)

# Early-Spike Launch Sniper — Pump.fun 6h Paper Sprint

A deterministic paper-trading bot for make.fun's `pumpfun-replay` template
(`agent-fun/replay/v2`, 6-hour pump.fun replay, 10 SOL paper capital).

## Strategy

Buy a launch in its first slot, only when the opening tape already shows real
momentum: the coin has run **+15–30%** from its create price, **≥ 2 SOL** of
net buy flow arrived, **3–6 distinct outside buyers** are in, the creator
bought at most 2 SOL in the create slot, never sold, and no single big dump
hit the curve. One 0.06 SOL buy per coin, no adds. Exit everything at **+30%**
take-profit, **−8%** stop-loss, or after **15 slots** — whichever comes first —
plus an exit when the creator sells or the coin goes stale (120 slots without
a trade). Paper money only; no real funds, no network, no randomness.

Why this shape: on pump.fun almost every coin spikes within its first slots
and then dies. A feature-vs-outcome analysis of 222 dev-window trips showed
the winners concentrated exactly where the run-up was already +15–30% and
the early net flow was ≥ 2 SOL, while later entries, adds, partial
take-profits and trailing stops only gave gains back on fast reversals.

## Run

```sh
PYTHONHASHSEED=0 python3 -P -s main.py
```

The bot speaks `agent-fun/replay/v2` on stdin/stdout (see `vendor/makefun_bot.py`,
the kit's Python SDK shim). It reads no clock, no environment and no network,
and every decision is a pure function of slot numbers and the events seen so
far, so two executions produce byte-identical action logs.

## Local verification

With the kit's dev dataset and a faithful local port of the kit's replay
engine (`~/workspace/makefun/replay_driver.py`, test tooling, not part of the
entry), two runs of v2 give byte-identical action logs:

- **Net PnL: −0.080 SOL** (dev window; the kit's own sniper pilot scores
  −0.49 SOL on the same window — the dev sample has a negative edge for every
  strategy tried, so v2 optimises for the smallest loss and drawdown)
- **56 round trips, all ≥ 0.01 SOL, 56 distinct mints** (guardrail: ≥ 20)
- **Max drawdown: 0.011** (guardrail: ≤ 0.50)
- **Fills: 112, rejected: 0, failed txs: 2**
- **Determinism: PASS** (byte-identical action logs across two runs)

v1 scored −1.236 SOL on the same window; the v2 revision (tighter entry
window, momentum + flow confirmation, no adds/partial-TP/trailing, 15-slot
max hold) is documented in the header of `main.py`.

## Files

- `main.py` — the bot (Python 3.13, standard library only)
- `vendor/makefun_bot.py` — the kit's Python SDK shim, vendored unchanged
- `LICENSE` — MIT
