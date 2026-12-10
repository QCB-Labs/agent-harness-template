import json
from pathlib import Path
import shutil

import httpx
import pytest
from mind_server.server import MindServer
from mind_server.capture_http import add_key, register
from mind_server.observations import ingest
from mind_server.capture import rebuild
from mind_server.sweep import sweep


def test_post_placeholder_cannot_replace_boundary(config):
    from mind_server.observations import trusted_ingest
    server = MindServer(config)
    try:
        body = dict(channel='tool:fixture.read', source={'kind':'site'},
            event=dict(client='antigravity', conversation='c', call='call', part=0), step=2)
        first = trusted_ingest(server.store, **body, raw='answer', status='generated', route='boundary')
        post = trusted_ingest(server.store, **body, raw=None, status='missing_result', route='hook')
        assert post['id'] == first['id']
        assert len(rebuild(server.store)) == 1
    finally:
        server.store.close()


