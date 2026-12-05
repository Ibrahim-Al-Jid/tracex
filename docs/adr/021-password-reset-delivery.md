# ADR-021: Password reset delivery over SMTP

Status: accepted. Engineering decision under the product owner's instruction of 2026-12-01 to build the reset delivery channel.

## Context
ADR-015 moved authentication to email and password and left password reset without a delivery channel: development wrote the
token to the server log, and every other environment discarded it. A reset link that never reaches the user is worse than no
reset feature, because the account holder cannot tell the difference between "no mail yet" and "nothing was sent".

## Decision
Reset links go out over one SMTP relay, configured with `TRACEX_SMTP_*` (see the table). Three cases, and no silent fourth:

| Situation | What happens |
| --- | --- |
| `TRACEX_SMTP_HOST` set | `SmtpResetDelivery` sends one plain-text message with the link |
| No host, `TRACEX_ENVIRONMENT=development` | the token goes to the server log (developer convenience) |
| No host, any other environment | the app refuses to start with a clear error |

## Why SMTP
Every mail provider (Postmark, SES, Mailgun, a corporate relay) speaks it, so choosing a provider stays an operational decision
and not a code change. It adds no vendor SDK to the dependency tree and no licence question. It is testable offline: the tests
run the real `smtplib` client against a local socket server that records what it is given.

## Configuration
| Name | Default | Meaning |
| --- | --- | --- |
| `TRACEX_SMTP_HOST` | empty | relay host; empty means no channel |
| `TRACEX_SMTP_PORT` | 587 | relay port |
| `TRACEX_SMTP_USERNAME` / `TRACEX_SMTP_PASSWORD` | empty | relay credentials; empty means no login |
| `TRACEX_SMTP_STARTTLS` | true | upgrade a plain connection with STARTTLS |
| `TRACEX_SMTP_SSL` | false | connect with implicit TLS (port 465 style) instead |
| `TRACEX_SMTP_TIMEOUT_SECONDS` | 10 | connect and send timeout |
| `TRACEX_MAIL_FROM` / `TRACEX_MAIL_FROM_NAME` | `no-reply@localhost` / `TraceX` | envelope and display sender |
| `TRACEX_RESET_LINK_BASE` | `https://localhost/reset/confirm` | the page the link opens; the token is appended as `?token=` |

## What this does not do
- No retry queue: a relay failure is logged (without the token) and the request still answers 202, so the user asks again.
- Sending is synchronous inside the request, bounded by the SMTP timeout. A queue belongs with the worker work in Phase 1.
- No bounce, complaint or suppression handling, and no DKIM/SPF/DMARC setup: those belong to the sending domain.
- The web app has no reset-confirm screen yet; the API route (`/auth/password-reset/confirm`) is implemented and tested.
