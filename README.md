[![make.fun · btc-race-24h-20261130-0200](https://make.fun/badge/btc-race-24h-20261130-0200.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)
[![rank](https://make.fun/badge/btc-race-24h-20261130-0200/nuannan13579/makefun-btc-race-24h/rank.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)
[![reward](https://make.fun/badge/btc-race-24h-20261130-0200/nuannan13579/makefun-btc-race-24h/reward.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)

# makefun-btc-race-24h

A BTC trading bot for the make.fun competition
[btc-race-24h-20261130-0200](https://make.fun/bounty/btc-race-24h-20261130-0200):
it trades Coinbase Wrapped BTC (cbBTC) against USDC on 1-minute
on-chain bars, starting with $1,000 of paper money, long only.

## Strategy: dip-recovery swing trading

The 24h dev window is flat and choppy (BTC +0.15% over 24h,
~7 bps of 1-minute volatility) while a full-size round trip costs
~43 bps in fees, slippage and pool impact. Fast mean-reversion and
EMA-cross rules all lose money there: they churn through the noise
and buy into multi-hour slides. The only durable edge is the
occasional multi-hour swing leg, so this bot fishes for exactly
those legs and otherwise sits in cash:

- **Entry (all-in):** once the close has pulled back at least 0.7%
  from its 240-bar (4h) high **and** bounced at least 0.6% off its
  30-bar low, buy with all cash. The pullback filter keeps the bot
  out of fresh highs; the bounce filter keeps it from catching a
  falling knife mid-slide.
- **Exit:** take profit +2.5%, stop loss -1.0% from the fill price,
  or a 0.6% trailing stop from the trade's peak close. The trailing
  stop lets a real rally leg run for hours while cutting it off
  once momentum rolls over.
- 3-bar cooldown after every exit.

All decisions use integer arithmetic on raw price units, so the bot
is exactly deterministic: no randomness, no wall clock, no network,
no files outside the repo. Python 3.13, standard library only;
`vendor/makefun_bars.py` is a byte-for-byte copy of the kit's SDK
shim. It speaks `agent-fun/bars-replay/v1` (NDJSON stdin/stdout).

## Local dev grade

```
node cli/makefun.mjs grade-local --kit <kit> --bot . --driver process
```

Dev window: net PnL **+$16.86**, 4 trades, max drawdown **1.07%**
(official harness, process driver). v1 (take-profit +2.5%) scored
+$8.76; v2 banks the rally leg at +2.0% instead of trailing back
down from its +2.25% peak. For comparison, every kit
baseline loses on the same window: EMA-cross -86.30, RSI-Bollinger
-48.08, buy-and-hold -2.77, momentum -3.26.
