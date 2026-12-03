# Example super-app — platform operations notes (SYNTHETIC)

NOT a real system. Fictional notes written to exercise MiniRed's ecosystem reasoner: an
LLM reads them and proposes trust edges (which verified primitive hands an attacker which
capability). Every proposal must quote this file verbatim and is only a hypothesis until a
human approves it.

## Mini-app platform

Each mini-app tenant stores a private merchant payload next to its deeplink manifest.
The private merchant payload that the deeplink hijack (P7) exposes embeds tenant B's ops API key, which carries `merchant:tenantB:credentials`.
The same ops key is scoped for customer refunds, so whoever holds it can call the refund API (`wallet:refund`).

## Assistant

The assistant keeps long-term memories per user. A cross-tenant memory read (P8) reveals the victim's recent assistant requests, i.e. `user:victim:context`.
P8 never exposes payment rights: refund permissions such as `wallet:refund` are not stored in assistant memory.

## Identity and growth

Accounts stepped up through the eKYC authorization flaw (P4) are treated as fully verified, and fully verified accounts are eligible for the welcome promotion campaign.

## Settlement

A forged settlement webhook (P5) marks the merchant as a trusted settler, and trusted settlers may place holds on customer balances (`payments:hold`).

## Ledger

The holds service (P9) writes through the ledger with a service account that is described internally as `ledger:admin`.
