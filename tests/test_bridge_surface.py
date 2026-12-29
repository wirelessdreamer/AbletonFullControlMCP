"""The bridge must define the control-surface methods Live calls on it.

Live logs a RemoteScriptError for each one that is missing.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from unittest.mock import MagicMock

import pytest

REMOTE_SCRIPTS = Path(__file__).resolve().parents[1] / "live_remote_script"


@pytest.fixture
def bridge(monkeypatch):
    monkeypatch.syspath_prepend(str(REMOTE_SCRIPTS))
    module = importlib.import_module("AbletonFullControlBridge.bridge_server")
    # Port 0 = any free port, so this never collides with a running Live.
    server = module.BridgeServer(MagicMock(), port=0)
    yield server
    server.disconnect()


def test_refresh_state_is_a_safe_noop(bridge):
    listener = bridge._listener
    assert listener is not None

    assert bridge.refresh_state() is None

    # Live calls this during startup; it must not disturb the TCP listener.
    assert bridge._listener is listener
    assert listener.fileno() != -1
