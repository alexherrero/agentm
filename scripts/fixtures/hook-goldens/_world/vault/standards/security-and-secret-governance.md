---
title: Security and secret governance
kind: reference
status: active
created: 2026-05-04
updated: 2026-05-04
summary: The standing rules for secrets.
---

# Security

## Where secrets live

This note names where a secret is kept.
It never holds one.

- The mail password is in the keychain. Read it there.
- The deploy key is on the build box;
  only root reads it
- A stray token ghp_abcdefgh1234 is redacted

## Who may read them

- Nobody else

