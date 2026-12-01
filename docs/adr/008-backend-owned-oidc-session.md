# ADR-008: Backend-owned OIDC session

Status: accepted (foundation)

## Context
The browser never stores provider tokens.

## Decision
Authorization-code flow with PKCE, state and nonce; opaque session cookie (HttpOnly, Secure, SameSite=Lax); only a SHA-256 hash is stored.

## Consequences
OIDC code is written and unit tests exist for sessions; the OIDC flow against a fake provider is a follow-up item.
