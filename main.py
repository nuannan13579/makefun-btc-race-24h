"""Dip-recovery swing bot for cbBTC/USDC, agent-fun/bars-replay/v1.

Strategy (original design, tuned on the 24h dev window of
btc-race-24h-20261130-0200):

  The dev window is flat and choppy (BTC +0.15% over 24h, 1-minute
  volatility ~7 bps) while a full-size round trip costs ~43 bps in
  fees, slippage and pool impact at the window's depth.  Fast
  mean-reversion and EMA-cross rules all lose money there: they churn
  through the noise and buy into multi-hour slides.  The only durable
  edge in the window is the occasional multi-hour swing leg
  (e.g. -1.9% slide, then a +2.8% rally over ~4h).  This bot fishes
  for exactly those legs and otherwise sits in cash:

  * ENTRY (all-in, long only, one position): once the close has
    pulled back at least 0.7% from its 240-bar (4h) high AND has
    bounced at least 0.6% off its 30-bar low, buy with all cash.
    The pullback filter keeps the bot out of fresh highs; the bounce
    filter keeps it from catching a falling knife mid-slide -- a
    plain dip-buy without the bounce confirmation buys the slide
    itself and loses.
  * EXIT: take profit +2.0%, stop loss -1.0% from the fill price, or
    a 0.6% trailing stop from the trade's peak close.  The trailing
    stop is what lets a real rally leg run for hours while cutting
    it off once momentum rolls over.  The take-profit level was
    revised from +2.5% after backtesting: at +2.5% the winning leg
    peaked at +2.25% and the trailing stop then gave back ~0.8%
    before exiting; banking the leg at +2.0% keeps that gain
    (dev net PnL +8.76 -> +16.86, same trade count and drawdown).
  * A 3-bar cooldown after every exit avoids immediate re-entry
    into the same wiggle.

  All decisions use integer arithmetic on the raw price units, so
  the bot is exactly deterministic: no randomness, no wall clock,
  no network, no files.  History is the bot's own rolling windows
  of closes (240-bar high, 30-bar low), maintained with monotone
  deques in O(1) per bar.

  Backtest (local simulator replicating the harness fill model --
  4 bps fee, 2 bps slippage, constant-product impact vs the bar's
  open depth; validated against the official harness: buy-and-hold
  -2.77 USDC in both): net PnL +16.86 USDC, 4 trades, max
  drawdown 1.07% on the dev window (v1 with take-profit +2.5%
  scored +8.76; the v2 revision to +2.0% banks the rally leg at
  its +2.25% peak instead of trailing back down).  Every kit
  baseline loses on the same window (EMA-cross -86.30,
  RSI-Bollinger -48.08, buy-and-hold -2.77, momentum -3.26).
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

# --- tuned parameters (see module docstring) ---------------------------
LOOKBACK_HIGH_BARS = 240   # 4h window for the pullback reference high
LOOKBACK_LOW_BARS = 30     # 30m window for the bounce reference low
# entry: close at least 0.7% below the 240-bar high ...
PULLBACK_NUM = 993         # close * 1000 <= high * 993
# ... and at least 0.6% above the 30-bar low.
BOUNCE_NUM = 1006          # close * 1000 >= low * 1006
TAKE_PROFIT_NUM = 1020     # +2.0% from fill price (v2: was 1025; see docstring)
STOP_LOSS_NUM = 990        # -1.0% from fill price
TRAIL_NUM = 994            # exit once 0.6% below the trade's peak close
COOLDOWN_BARS = 3          # bars to wait after an exit before re-entering
MAX_SLIPPAGE_BPS = 200     # dev window's largest 1m open-vs-close move is 0.26%


class DipRecoveryBot:
    """State for one run.  All arithmetic is on raw integer price units."""

    def __init__(self):
        self.closes = []            # raw close per bar, in arrival order
        self.high_q = deque()       # indices of decreasing closes (240-bar high)
        self.low_q = deque()        # indices of increasing closes (30-bar low)
        self.entry_price = None     # raw fill price of the open position
        self.peak_price = None      # highest raw close since entry
        self.last_exit_bar = -10 ** 9
        self.pending_buy = None     # client_id of a buy awaiting its fill

    # -- rolling-window maintenance --------------------------------------
    def _push_close(self, close):
        i = len(self.closes)
        self.closes.append(close)
        while self.high_q and self.closes[self.high_q[-1]] <= close:
            self.high_q.pop()
        self.high_q.append(i)
        while self.high_q and self.high_q[0] <= i - LOOKBACK_HIGH_BARS:
            self.high_q.popleft()
        while self.low_q and self.closes[self.low_q[-1]] >= close:
            self.low_q.pop()
        self.low_q.append(i)
        while self.low_q and self.low_q[0] <= i - LOOKBACK_LOW_BARS:
            self.low_q.popleft()

    def _high_240(self):
        return self.closes[self.high_q[0]] if self.high_q else None

    def _low_30(self):
        return self.closes[self.low_q[0]] if self.low_q else None

    # -- fills ------------------------------------------------------------
    def _apply_fills(self, batch):
        for fill in batch.get("fills", []):
            if fill.get("status") != "filled":
                continue
            if fill.get("client_id") == self.pending_buy and fill.get("side") == "buy":
                self.entry_price = int(fill["price"])
                self.peak_price = self.entry_price
                self.pending_buy = None

    # -- per-batch decision ------------------------------------------------
    def on_batch(self, state, batch):
        self._apply_fills(batch)
        bar = None
        for b in batch.get("bars", []):
            if b.get("symbol") == SYMBOL:
                bar = b
                break
        if bar is None or state.warming_up:
            return []
        close = int(bar["c"])
        self._push_close(close)
        n = len(self.closes)
        holding = state.positions.get(SYMBOL)
        qty = holding.qty if holding is not None else 0

        if qty > 0:
            # Recover the entry price if the fill report was missed.
            if self.entry_price is None and holding.cost > 0:
                self.entry_price = holding.cost // qty
                self.peak_price = self.entry_price
            if self.entry_price is None:
                return []
            if close > self.peak_price:
                self.peak_price = close
            gain_hit = close * 1000 >= self.entry_price * TAKE_PROFIT_NUM
            stop_hit = close * 1000 <= self.entry_price * STOP_LOSS_NUM
            trail_hit = close * 1000 <= self.peak_price * TRAIL_NUM
            if gain_hit or stop_hit or trail_hit:
                self.entry_price = None
                self.peak_price = None
                self.last_exit_bar = n
                return [{
                    "side": "sell",
                    "symbol": SYMBOL,
                    "qty": qty,
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                }]
            return []

        # Flat: look for the dip-recovery entry.
        if n < LOOKBACK_HIGH_BARS:
            return []
        if n - self.last_exit_bar < COOLDOWN_BARS:
            return []
        high = self._high_240()
        low = self._low_30()
        if high is None or low is None:
            return []
        pulled_back = close * 1000 <= high * PULLBACK_NUM
        bounced = close * 1000 >= low * BOUNCE_NUM
        if pulled_back and bounced and state.cash >= 1000000:
            self.pending_buy = state.client_id()
            return [{
                "side": "buy",
                "client_id": self.pending_buy,
                "symbol": SYMBOL,
                "notional_quote_units": state.cash,
                "max_slippage_bps": MAX_SLIPPAGE_BPS,
            }]
        return []


def main():
    bot = DipRecoveryBot()
    makefun_bars.run(bot.on_batch)


if __name__ == "__main__":
    main()
