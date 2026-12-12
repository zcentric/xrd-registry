import datetime

import pytest


@pytest.fixture(autouse=True)
def _outside_maintenance_windows(monkeypatch):
    """Render tests never call the cloud: pin the clock to a Wednesday noon, outside every example's window.
    Tests that need the window open set maintenance._now themselves."""
    from registry.xrds.cache import maintenance
    monkeypatch.setattr(maintenance, '_now', lambda: datetime.datetime(2026, 12, 16, 12, 0, tzinfo=datetime.UTC))
