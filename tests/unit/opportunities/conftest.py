import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "rights"))   # shared known-good records

import pytest  # noqa: E402
from rights_factory import RULES  # noqa: E402

from clipfactory.rights import RuleEngine  # noqa: E402


@pytest.fixture(scope="session")
def engine():
    return RuleEngine.load(RULES)
