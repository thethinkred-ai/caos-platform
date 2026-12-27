# ADR-0005: Agents read the catalog and write only what a human confirmed

## Status

Accepted (27.12.2026). Part 1 (catalog, visibility) implemented in migration `0018`;
part 2 (representation, confirmed writes) follows the contract in
`kollektiv/docs/CAOS-INTEGRATION.md` §3.

## Decision

1. **Projects are private by default.** A project is readable without authentication
   only when its owner sets `is_public`. The public catalog (`/api/v1/catalog/*`) returns
   exactly the contract fields for those projects — never emails, owner ids or members —
   and a closed project is indistinguishable from a missing one (`404 PROJECT_NOT_PUBLIC`).
   Draft and rejected goals are not published.
2. **An agent never acts in CAOS on its own authority.** A personal agent (Kollektiv)
   reads the catalog, negotiates in the hub, and obtains its owner's explicit confirmation
   for every commitment. The record in CAOS is written afterwards by the hub on behalf of
   the owner, carries a reference to that confirmation in the audit trail, and is attributed
   to the human — not to the agent and not to a service account.
3. **Representation is granted by the owner in one action** (a link sent to the owner's
   email), without the owner having to work inside CAOS: the account and the grant are
   created by that confirmation.

## Rationale

People did not fill CAOS by hand: five months produced a handful of goals and no votes.
The answer is not a better form but no form — a person talks to their own agent, and the
agent fills the structure. That only works if agents can see what exists (part 1) and if
what they write is what a person actually decided (part 2).

Part 2 is ADR-0003 restated for agents: AI still never mutates domain state directly. The
write-path is no longer an `AIProposal` reviewed in a UI, but the same relationship — a
human decision recorded first, the change attributed to that human. An agent holding a
standing permission to "participate" would let it take obligations for a person; that is
exactly what the Kollektiv charter and the article forbid. Keeping the grant narrow and
per-decision is what makes the convenience safe.

The catalog is opt-in because the database contains drafts that must not be published.
Aggregates in `/catalog/stats` are counts only, with no personal data.
