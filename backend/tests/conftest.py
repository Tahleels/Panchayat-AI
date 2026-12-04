import warnings

import pytest

from panchayat.agents import fake_llm
from panchayat.config import Settings
from panchayat.services.council_service import CouncilService

warnings.filterwarnings("ignore", category=DeprecationWarning)


@pytest.fixture
def settings() -> Settings:
    return Settings(
        env="test", fake_llm=True, backend="memory", turn_timeout_s=5.0, round_timeout_s=30.0,
        max_rounds=2, speakers_per_round=3, max_specialists=4, max_guest_experts=1,
    )


@pytest.fixture
def service(settings: Settings) -> CouncilService:
    return CouncilService(settings)


@pytest.fixture(autouse=True)
def _reset_fake():
    fake_llm.SLOW_AGENTS.clear()
    yield
    fake_llm.SLOW_AGENTS.clear()
