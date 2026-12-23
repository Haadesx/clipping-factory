import pytest
from rights_factory import RULES

from clipfactory.rights import RuleEngine


@pytest.fixture(scope="session")
def engine():
    return RuleEngine.load(RULES)
