import json
from pathlib import Path
import pytest
from mind_server.config import load_config


@pytest.fixture
def config_path(tmp_path):
    path = tmp_path / 'config.json'
    path.write_text((Path(__file__).parents[1] / 'config.example.json').read_text())
    (tmp_path / 'foundation.txt').write_bytes(b'Fixture foundation.\n')
    return path


@pytest.fixture
def config(config_path):
    return load_config(config_path)
