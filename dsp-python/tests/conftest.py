import numpy as np
import pytest
from ancdsp.evaluation import make_primary_path, make_secondary_path

FS = 16000


@pytest.fixture(scope="session")
def paths():
    return make_primary_path(FS), make_secondary_path(FS)
