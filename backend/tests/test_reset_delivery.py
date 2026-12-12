"""Password reset delivery (ADR-021): the SMTP channel really sends, and a missing channel is never silent."""

from __future__ import annotations

import email
import logging
import socket
import threading

import pytest
from pydantic import SecretStr

from tracex.core.settings import Settings
from tracex.modules.identity.reset import DevLogResetDelivery, SmtpResetDelivery, delivery_from_settings

SECRET = SecretStr("z" * 40)


class Relay(threading.Thread):
    """A one-connection SMTP server that records the commands and the message body it is given."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.commands: list[str] = []
        self.messages: list[str] = []

    def run(self) -> None:
        # One connection, then the listening socket goes: it is the server's, and a test that leaves it open leaks a
        # socket the interpreter reports at collection.
        try:
            conn, _ = self.sock.accept()
        finally:
            self.sock.close()
        with conn, conn.makefile("rwb") as f:
            def say(line: str) -> None:
                f.write(line.encode() + b"\r\n")
                f.flush()

            say("220 relay ready")
            body: list[str] = []
            in_data = False
            for raw in f:
                line = raw.decode().rstrip("\r\n")
                if in_data:
                    if line == ".":
                        in_data = False
                        self.messages.append("\n".join(body))
                        body = []
                        say("250 queued")
                    else:
                        body.append(line)
                    continue
                self.commands.append(line)
                verb = line.split(" ")[0].upper()
                if verb == "DATA":
                    in_data = True
                    say("354 go ahead")
                elif verb == "QUIT":
                    say("221 bye")
                    return
                else:
                    say("250 ok")


def _settings(port: int, **overrides: object) -> Settings:
    values: dict[str, object] = {"session_secret": SECRET, "environment": "production", "smtp_host": "127.0.0.1",
                                 "smtp_port": port, "smtp_starttls": False, "mail_from": "no-reply@tracex.example",
                                 "reset_link_base": "https://tracex.example/reset/confirm"}
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def test_smtp_delivery_sends_the_link_and_keeps_the_token_out_of_the_log(caplog):
    relay = Relay()
    relay.start()
    caplog.set_level(logging.DEBUG)
    delivery_from_settings(_settings(relay.port)).deliver("user@example.com", "tok-123")
    relay.join(5)
    message = email.message_from_string(relay.messages[0])
    body = message.get_payload(decode=True).decode()
    assert message["To"] == "user@example.com"
    assert message["Subject"] == "Reset your TraceX password"
    assert "https://tracex.example/reset/confirm?token=tok-123" in body
    assert body.count("tok-123") == 1  # the link is the only place the token appears
    assert "tok-123" not in caplog.text
    assert any(c.upper().startswith("MAIL FROM") for c in relay.commands)


def test_link_keeps_an_existing_query_string_and_escapes_the_token():
    delivery = SmtpResetDelivery(_settings(2525, reset_link_base="https://tracex.example/reset?step=confirm"))
    assert delivery.link("a b/c") == "https://tracex.example/reset?step=confirm&token=a%20b%2Fc"
    assert delivery.message("user@example.com", "tok-456")["To"] == "user@example.com"


def test_delivery_raises_when_the_relay_is_unreachable():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]  # bound then closed: the port refuses connections
    with pytest.raises(OSError):
        SmtpResetDelivery(_settings(port)).deliver("user@example.com", "tok-789")


def test_development_without_smtp_uses_the_log_channel():
    assert isinstance(delivery_from_settings(Settings(session_secret=SECRET, environment="development")), DevLogResetDelivery)


@pytest.mark.parametrize("environment", ["production", "staging", ""])
def test_other_environments_refuse_to_start_without_a_channel(environment):
    with pytest.raises(RuntimeError, match="TRACEX_SMTP_HOST"):
        delivery_from_settings(Settings(session_secret=SECRET, environment=environment))


def test_smtp_channel_wins_over_the_development_log():
    assert isinstance(delivery_from_settings(_settings(2525, environment="development")), SmtpResetDelivery)


def _logged_by(delivery, address="dev@example.com"):
    from tracex.core.ids import new_token  # noqa: PLC0415

    token = new_token(32)  # a real one: it has no known secret shape, so no scrubber can be what hides it
    import io  # noqa: PLC0415
    import logging  # noqa: PLC0415

    from tracex.infrastructure.observability import logging as obslog  # noqa: PLC0415

    buf = io.StringIO()
    root = logging.getLogger()
    saved, level = list(root.handlers), root.level
    try:
        obslog.configure_logging(stream=buf)
        delivery.deliver(address, token)
    finally:
        root.handlers[:] = saved
        root.setLevel(level)
    return buf.getvalue(), token, address


def test_the_development_channel_does_not_log_the_reset_token_unless_asked_to():
    """Kills logging the token unconditionally (the reset token is a live credential for the account)."""
    out, token, address = _logged_by(delivery_from_settings(Settings(session_secret=SECRET, environment="development")))
    assert token not in out
    assert address in out and "not logged" in out


def test_the_development_channel_logs_the_token_when_the_flag_is_set():
    out, token, address = _logged_by(delivery_from_settings(
        Settings(session_secret=SECRET, environment="development", dev_log_reset_token=True)))
    assert token in out and address in out


def test_the_flag_defaults_off_and_is_read_from_the_environment(monkeypatch):
    assert Settings(session_secret=SECRET).dev_log_reset_token is False
    monkeypatch.setenv("TRACEX_DEV_LOG_RESET_TOKEN", "true")
    assert Settings(session_secret=SECRET).dev_log_reset_token is True


def test_the_flag_does_not_turn_the_log_channel_on_outside_development():
    with pytest.raises(RuntimeError, match="TRACEX_SMTP_HOST"):
        delivery_from_settings(Settings(session_secret=SECRET, environment="production", dev_log_reset_token=True))
