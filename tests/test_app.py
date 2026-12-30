"""How the watcher starts when the calendar server is not there yet."""

from __future__ import annotations

import threading
from collections.abc import Iterable

import pytest

from email_to_cal import app
from email_to_cal.cal import CalendarUnavailable, CalendarUnreachable
from email_to_cal.config import Settings
from email_to_cal.prefs import Prefs


class Watcher:
    """Runs the main loop against a calendar that fails as told, then works."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, failures: list[Exception]) -> None:
        self.failures = failures
        self.stopping = threading.Event()
        self.waits: list[int] = []
        self.fatal: list[str] = []
        self.polled = False
        watcher = self

        class FakeCalendar:
            def __init__(self, settings: Settings) -> None:
                pass

            def resolve(self, names: Iterable[str]) -> dict[str, str]:
                if watcher.failures:
                    raise watcher.failures.pop(0)
                return {name: "https://caldav.example/b/" for name in names}

        class FakeMailbox:
            def __init__(self, settings: Settings, colour: str) -> None:
                pass

            def connect(self) -> None:
                watcher.polled = True
                watcher.stopping.set()

            def close(self) -> None:
                pass

        class FakeNotifier:
            def __init__(self, settings: Settings, prefs: Prefs) -> None:
                pass

            def fatal(self, message: str) -> None:
                watcher.fatal.append(message)

        monkeypatch.setattr(app, "CalendarClient", FakeCalendar)
        monkeypatch.setattr(app, "Mailbox", FakeMailbox)
        monkeypatch.setattr(app, "Notifier", FakeNotifier)
        monkeypatch.setattr(app, "sleep_with_backoff", lambda n, _: self.waits.append(n))


def test_an_unreachable_calendar_is_retried_until_it_answers(
    settings: Settings, preferences: Prefs, monkeypatch: pytest.MonkeyPatch
) -> None:
    watcher = Watcher(monkeypatch, [CalendarUnreachable("no dns"), CalendarUnreachable("no dns")])

    app.run(settings, preferences, watcher.stopping)

    assert watcher.waits == [0, 1]
    assert watcher.polled
    # Nothing here needs a human, so nobody is told the service stopped.
    assert watcher.fatal == []


def test_a_refusal_stops_the_watcher_at_once(
    settings: Settings, preferences: Prefs, monkeypatch: pytest.MonkeyPatch
) -> None:
    watcher = Watcher(monkeypatch, [CalendarUnavailable("password rejected")])

    with pytest.raises(CalendarUnavailable, match="password rejected"):
        app.run(settings, preferences, watcher.stopping)

    assert watcher.waits == []
    assert watcher.fatal == ["password rejected"]


def test_stopping_while_the_calendar_is_unreachable_is_clean(
    settings: Settings, preferences: Prefs, monkeypatch: pytest.MonkeyPatch
) -> None:
    watcher = Watcher(monkeypatch, [CalendarUnreachable("no dns")])
    monkeypatch.setattr(app, "sleep_with_backoff", lambda *_: watcher.stopping.set())

    app.run(settings, preferences, watcher.stopping)

    assert not watcher.polled
    assert watcher.fatal == []
