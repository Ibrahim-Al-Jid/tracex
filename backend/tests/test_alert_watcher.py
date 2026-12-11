"""The alert watcher (F2): events instead of a repeated line, the webhook, and a database that goes away."""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from sqlalchemy import create_engine, text
from tests.helpers import make_world

from tracex.infrastructure.observability.alerting import AlertEvent, Tracker, send_webhook, webhook_url_problem
from tracex.infrastructure.observability.health import Alert
from tracex.worker import alerts as watcher

T0 = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
QUEUE = Alert("queue_age", 400.0, 300, "the oldest queued job has waited past the alert threshold")
BEAT = Alert("worker_heartbeat", 90.0, 60, "a leased job has not sent a heartbeat within the stale threshold")


def test_a_firing_alert_is_announced_once_then_again_only_after_the_repeat_window() -> None:
    t = Tracker(repeat_seconds=900)
    assert [(e.alert, e.state) for e in t.update([QUEUE], T0)] == [("queue_age", "firing")]
    assert t.update([QUEUE], T0 + timedelta(seconds=60)) == []
    assert t.update([QUEUE], T0 + timedelta(seconds=899)) == []
    assert [e.state for e in t.update([QUEUE], T0 + timedelta(seconds=900))] == ["firing"]


def test_an_alert_that_stops_firing_is_announced_as_cleared_once() -> None:
    t = Tracker()
    t.update([QUEUE, BEAT], T0)
    events = t.update([BEAT], T0 + timedelta(seconds=60))
    assert [(e.alert, e.state) for e in events] == [("queue_age", "cleared")]
    assert t.update([BEAT], T0 + timedelta(seconds=120)) == []
    assert [(e.alert, e.state) for e in t.update([], T0 + timedelta(seconds=180))] == [("worker_heartbeat", "cleared")]
    assert t.update([], T0 + timedelta(seconds=240)) == []


@pytest.mark.parametrize("url,ok", [
    ("https://hooks.example.test/T000/B000/xyz", True), ("http://localhost:9000/hook", True), ("http://127.0.0.1:9000/", True),
    ("http://hooks.example.test/x", False), ("ftp://hooks.example.test/x", False), ("hooks.example.test", False), ("", False),
])
def test_webhook_urls_must_be_https_unless_local(url: str, ok: bool) -> None:
    assert (webhook_url_problem(url) is None) is ok


class _Receiver:
    def __init__(self, status: int) -> None:
        got: list[dict] = []
        outer = got

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): ...

            def do_POST(self):
                outer.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(status)
                self.end_headers()

        self.got = got
        self.server = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}/hook"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        # shutdown() stops the loop; server_close() releases the listening socket, and without it the interpreter reports
        # the socket at collection as an unclosed resource, which the suite treats as a failure.
        self.server.shutdown()
        self.server.server_close()


def test_the_webhook_gets_the_event_and_a_text_line_and_a_failure_is_only_reported() -> None:
    ok = _Receiver(200)
    bad = _Receiver(500)
    try:
        ev = AlertEvent("queue_age", "firing", 400.0, 300, "waited too long")
        assert send_webhook(ok.url, ev) is True
        assert ok.got[0]["alert"] == "queue_age" and ok.got[0]["state"] == "firing"
        assert "queue_age" in ok.got[0]["text"] and "400s" in ok.got[0]["text"]
        assert send_webhook(bad.url, ev) is False
        assert send_webhook("http://127.0.0.1:1/none", ev, timeout=1) is False  # nothing listens: reported, not raised
    finally:
        ok.close()
        bad.close()


def test_a_pass_announces_a_stuck_queue_once_and_a_dead_database_does_not_stop_the_watcher(engine, capsys) -> None:
    w = make_world(engine)
    with engine.begin() as c:
        c.execute(text("INSERT INTO jobs(project_id,run_id,idempotency_key,created_at) VALUES (:p,:r,'k-1',:c)"),
                  {"p": w["project_id"], "r": w["run_id"], "c": datetime.now(UTC) - timedelta(minutes=10)})
    tracker = Tracker()
    first = watcher.watch_pass(engine, tracker, "")
    assert [(e.alert, e.state) for e in first] == [("queue_age", "firing")]
    assert json.loads(capsys.readouterr().out.strip())["alert"] == "queue_age"
    assert watcher.watch_pass(engine, tracker, "") == [] and capsys.readouterr().out == ""
    dead = create_engine("postgresql+psycopg://nobody:x@127.0.0.1:1/none", connect_args={"connect_timeout": 1})
    assert watcher.watch_pass(dead, tracker, "") == []  # logged, no events, no exception; the alert is not "cleared"
    assert watcher.watch_pass(engine, tracker, "") == []  # back up: still firing, not announced again
