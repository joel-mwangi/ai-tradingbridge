import pytest

from app.strategy.intelligence import StrategyCandidate, StrategyIntelligence
from app.strategy.martingale import GlobalMartingale


def test_intelligence_selects_highest_conservative_expected_return():
    selector = StrategyIntelligence(minimum_probability=0.5, uncertainty_z=1.0)
    candidates = [
        StrategyCandidate("rise_fall", "R_50", "CALL", 0.72, 0.02, 1.0, 1.8),
        StrategyCandidate("even_odd", "R_50", "DIGITEVEN", 0.70, 0.01, 1.0, 1.9),
        StrategyCandidate("over_under", "R_50", "DIGITOVER", 0.65, 0.01, 1.0, 1.7),
    ]

    decision = selector.decide(candidates)

    assert decision.action == "TRADE"
    assert decision.candidate.strategy == "even_odd"
    assert decision.conservative_probability == pytest.approx(0.69)
    assert decision.expected_profit == pytest.approx(0.311)


def test_intelligence_returns_wait_when_no_positive_ev_candidate():
    selector = StrategyIntelligence(minimum_probability=0.5)
    candidate = StrategyCandidate("rise_fall", "R_50", "CALL", 0.51, 0.02, 1.0, 1.8)

    decision = selector.decide([candidate])

    assert decision.action == "WAIT"
    assert decision.candidate is None


def test_intelligence_rejects_strategy_contract_type_mismatch():
    selector = StrategyIntelligence()
    candidate = StrategyCandidate("even_odd", "R_50", "CALL", 0.9, 0.0, 1.0, 2.0)

    assert selector.decide([candidate]).action == "WAIT"


def test_global_martingale_increases_after_loss_and_resets_after_recovery_win():
    manager = GlobalMartingale(
        base_stake=1.0, multiplier=2.0, max_recovery_steps=3,
        max_stake=8.0, max_session_loss=20.0,
    )

    assert manager.authorize(1.0, 1.9).stake == pytest.approx(1.0)
    manager.record_settlement(-1.0)
    assert manager.next_stake == pytest.approx(2.0)

    # The same manager is shared across strategy types; no per-strategy reset.
    assert manager.authorize(1.0, 2.0).stake == pytest.approx(2.0)
    manager.record_settlement(-2.0)
    assert manager.next_stake == pytest.approx(4.0)

    manager.record_settlement(6.0)
    assert manager.next_stake == pytest.approx(1.0)
    assert manager.accumulated_loss == pytest.approx(0.0)


def test_martingale_blocks_quote_that_cannot_recover_accumulated_loss():
    manager = GlobalMartingale(base_stake=1.0, max_stake=8.0)
    manager.record_settlement(-1.0)

    authorization = manager.authorize(1.0, 1.4)

    assert not authorization.approved
    assert authorization.stake is None
    assert "cannot recover" in authorization.reason


def test_martingale_blocks_after_recovery_step_limit():
    manager = GlobalMartingale(
        base_stake=1.0, multiplier=2.0, max_recovery_steps=1,
        max_stake=8.0, max_session_loss=20.0,
    )
    manager.record_settlement(-1.0)
    assert manager.authorize(1.0, 2.5).approved
    manager.record_settlement(-2.0)

    authorization = manager.authorize(1.0, 3.0)

    assert not authorization.approved
    assert manager.stopped


def test_martingale_stops_at_session_loss_limit():
    manager = GlobalMartingale(
        base_stake=1.0, max_stake=8.0, max_session_loss=3.0,
    )
    manager.record_settlement(-3.0)

    authorization = manager.authorize(1.0, 2.0)

    assert not authorization.approved
    assert manager.stopped
