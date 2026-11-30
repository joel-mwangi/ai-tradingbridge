"""Payout-aware selector for independently generated strategy probabilities.

This module does not train models or infer probabilities from raw ticks. It
accepts calibrated candidate estimates from strategy-specific model adapters,
compares conservative expected value, and returns WAIT when none qualify.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable

SUPPORTED_STRATEGIES = frozenset({"rise_fall", "even_odd", "over_under"})


@dataclass(frozen=True)
class StrategyCandidate:
    strategy: str
    symbol: str
    contract_type: str
    probability: float
    probability_std: float
    ask_price: float
    payout: float


@dataclass(frozen=True)
class StrategyDecision:
    action: str
    candidate: StrategyCandidate | None
    conservative_probability: float | None
    expected_profit: float | None
    expected_return: float | None
    reason: str


@dataclass(frozen=True)
class StrategyIntelligence:
    """Select the highest conservative payout-adjusted EV candidate."""

    minimum_probability: float = 0.50
    minimum_expected_return: float = 0.0
    uncertainty_z: float = 1.0

    def __post_init__(self) -> None:
        if not 0.0 <= self.minimum_probability <= 1.0:
            raise ValueError("minimum_probability must be between 0 and 1.")
        if not math.isfinite(self.minimum_expected_return):
            raise ValueError("minimum_expected_return must be finite.")
        if not math.isfinite(self.uncertainty_z) or self.uncertainty_z < 0:
            raise ValueError("uncertainty_z must be finite and non-negative.")

    @staticmethod
    def _valid(candidate: StrategyCandidate) -> bool:
        if candidate.strategy not in SUPPORTED_STRATEGIES:
            return False
        if not candidate.symbol or not candidate.contract_type:
            return False
        allowed_contracts = {
            "rise_fall": {"CALL", "PUT"},
            "even_odd": {"DIGITEVEN", "DIGITODD"},
            "over_under": {"DIGITOVER", "DIGITUNDER"},
        }
        if candidate.contract_type not in allowed_contracts[candidate.strategy]:
            return False
        values = (
            candidate.probability,
            candidate.probability_std,
            candidate.ask_price,
            candidate.payout,
        )
        if any(isinstance(value, bool) or not isinstance(value, (int, float)) for value in values):
            return False
        if any(not math.isfinite(float(value)) for value in values):
            return False
        return (
            0.0 <= candidate.probability <= 1.0
            and 0.0 <= candidate.probability_std <= 0.5
            and candidate.ask_price > 0
            and candidate.payout > candidate.ask_price
        )

    def decide(self, candidates: Iterable[StrategyCandidate]) -> StrategyDecision:
        """Return the best eligible trade, or WAIT.

        Deriv proposal payout is treated as gross return including the stake.
        Expected net profit = p * gross_payout - purchase_price. The probability
        is reduced by uncertainty_z standard deviations before selection.
        """
        eligible: list[tuple[float, float, StrategyCandidate, float]] = []
        rejected = 0
        for candidate in candidates:
            if not self._valid(candidate):
                rejected += 1
                continue
            conservative_p = max(
                0.0,
                candidate.probability - self.uncertainty_z * candidate.probability_std,
            )
            expected_profit = conservative_p * candidate.payout - candidate.ask_price
            expected_return = expected_profit / candidate.ask_price
            if conservative_p < self.minimum_probability:
                continue
            if expected_return < self.minimum_expected_return:
                continue
            eligible.append((expected_return, expected_profit, candidate, conservative_p))

        if not eligible:
            return StrategyDecision(
                "WAIT", None, None, None, None,
                f"No candidate passed conservative probability and payout-adjusted EV checks "
                f"({rejected} invalid candidate(s) rejected).",
            )

        expected_return, expected_profit, candidate, conservative_p = max(
            eligible, key=lambda item: (item[0], item[1])
        )
        return StrategyDecision(
            "TRADE", candidate, conservative_p, expected_profit, expected_return,
            f"Selected {candidate.strategy} {candidate.contract_type} using the highest "
            f"conservative expected return among {len(eligible)} eligible candidate(s).",
        )
