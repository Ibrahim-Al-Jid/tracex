# ADR-008: Backend-owned OIDC session

Status: accepted (foundation)

## Context
The browser never stores provider tokens.

## Decision
Authorization-code flow with PKCE, state and nonce; opaque session cookie (HttpOnly, Secure, SameSite=Lax); only a SHA-256 hash is stored.

## Consequences
Sessions, CSRF/Origin and the OIDC client are tested (fake provider). Wiring the login and callback routes and a real-provider test are open.
