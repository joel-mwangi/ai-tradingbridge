"""Global, payout-aware Martingale stake progression for the combined bot.

The progression is shared across Rise/Fall, Even/Odd and Over/Under. It is
deliberately separate from model probabilities and fails closed when a quote
cannot cover the accumulated recovery loss within configured risk limits.
"""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class StakeAuthorization:
    approved: bool
    stake: float | None
    reason: str


@dataclass
class GlobalMartingale:
    base_stake: float
    multiplier: float = 2.0
    max_recovery_steps: int = 3
    max_stake: float = 8.0
    max_session_loss: float = 20.0
    consecutive_losses: int = 0
    accumulated_loss: float = 0.0
    session_profit: float = 0.0
    stopped: bool = False

    def __post_init__(self) -> None:
        numeric = (self.base_stake, self.multiplier, self.max_stake, self.max_session_loss)
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) for v in numeric):
            raise ValueError("Martingale monetary settings must be finite numbers.")
        if self.base_stake <= 0 or self.multiplier <= 1:
            raise ValueError("base_stake must be positive and multiplier must exceed 1.")
        if type(self.max_recovery_steps) is not int or self.max_recovery_steps < 0:
            raise ValueError("max_recovery_steps must be a non-negative integer.")
        if self.max_stake < self.base_stake or self.max_session_loss <= 0:
            raise ValueError("max_stake must cover base_stake and max_session_loss must be positive.")

    @property
    def next_stake(self) -> float:
        return self.base_stake * (self.multiplier ** self.consecutive_losses)

    def authorize(self, ask_price: float, gross_payout: float) -> StakeAuthorization:
        """Authorize a stake using the actual quote's gross payout ratio."""
        if self.stopped:
            return StakeAuthorization(False, None, "Martingale sequence is stopped.")
        if self.session_profit <= -self.max_session_loss:
            self.stopped = True
            return StakeAuthorization(False, None, "Maximum session loss reached.")
        if self.consecutive_losses > self.max_recovery_steps:
            self.stopped = True
            return StakeAuthorization(False, None, "Maximum recovery steps exhausted.")

        stake = self.next_stake
        if not math.isfinite(stake) or stake > self.max_stake:
            self.stopped = True
            return StakeAuthorization(False, None, "Calculated stake exceeds the configured maximum stake.")
        if (
            isinstance(ask_price, bool) or isinstance(gross_payout, bool)
            or not isinstance(ask_price, (int, float))
            or not isinstance(gross_payout, (int, float))
            or not math.isfinite(float(ask_price))
            or not math.isfinite(float(gross_payout))
            or ask_price <= 0
            or gross_payout <= ask_price
        ):
            return StakeAuthorization(False, None, "Invalid quote: gross payout must exceed a positive purchase price.")

        net_profit_ratio = (float(gross_payout) - float(ask_price)) / float(ask_price)
        projected_net_profit = stake * net_profit_ratio
        if projected_net_profit + 1e-9 < self.accumulated_loss:
            return StakeAuthorization(
                False, None,
                "Quote cannot recover accumulated losses at the configured multiplier and stake limits.",
            )
        return StakeAuthorization(True, stake, "Stake passed global progression, quote-recovery and risk-limit checks.")

    def record_settlement(self, net_profit: float) -> None:
        """Update the one global sequence from confirmed net contract profit."""
        if isinstance(net_profit, bool) or not isinstance(net_profit, (int, float)) or not math.isfinite(float(net_profit)):
            self.stopped = True
            raise ValueError("Confirmed settlement net profit must be a finite number.")
        result = float(net_profit)
        self.session_profit += result
        if result < 0:
            self.accumulated_loss += abs(result)
            self.consecutive_losses += 1
        elif result > 0:
            self.consecutive_losses = 0
            self.accumulated_loss = 0.0
        # A zero-P/L settlement neither resets nor advances the recovery sequence.
        if self.session_profit <= -self.max_session_loss:
            self.stopped = True

    def reset_session(self) -> None:
        """Explicit operator reset; only valid after a stopped session is reviewed."""
        self.consecutive_losses = 0
        self.accumulated_loss = 0.0
        self.session_profit = 0.0
        self.stopped = False
