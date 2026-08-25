# Domain Docs

How the engineering skills should consume this repo's domain documentation when exploring the codebase.

## Before exploring, read these

- **`CONTEXT.md`** at the repo root
- **`docs/adr/`**: read ADRs that touch the area being explored

If a file or directory does not exist, proceed silently. The `/domain-modeling` skill creates them lazily when terms or decisions are resolved.

## Use the glossary's vocabulary

When output names a domain concept, use the term as defined in `CONTEXT.md`. Do not drift to synonyms listed under `_Avoid_`.

If a needed concept is not in the glossary, treat it as a gap for `/domain-modeling` rather than silently inventing terminology.

## Flag ADR conflicts

If output contradicts an existing ADR, surface it explicitly rather than silently overriding it.

## Layout

This is a single-context repository: `CONTEXT.md` is at the root and ADRs live under `docs/adr/`.
