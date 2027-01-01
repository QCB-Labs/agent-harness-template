"""Guard for the private mcp parts that session revocation relies on (brief 74 fix 3)."""
import pytest
from mind_server.server import MindServer, check_session_manager


def test_installed_mcp_has_revocation_internals(config):
    server = MindServer(config)
    try:
        server.streamable_http_app()  # raises if the internals are gone
        check_session_manager(server.session_manager)
    finally:
        server.store.close()


@pytest.mark.parametrize('missing', ['_server_instances', '_discard_session'])
def test_missing_internals_refuse_to_serve(missing):
    class Manager:
        def __init__(self):
            self._server_instances = {}

        async def _discard_session(self, session_id, transport):
            pass

    manager = Manager()
    if missing == '_server_instances':
        del manager._server_instances
    else:
        manager._discard_session = None
    with pytest.raises(RuntimeError, match='revocation'):
        check_session_manager(manager)
