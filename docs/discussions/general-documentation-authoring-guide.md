# General Documentation Authoring Guide

Status: non-normative process reference

## Purpose

Use this guide when creating, restructuring, or revising repository
documentation. It complements the repository rules in
[`AGENTS.md`](../../AGENTS.md) and does not define product or implementation
contracts.

## Establish The Document Contract

Before writing, identify the document's:

- purpose: requirement, design, plan, procedure, reference, or status;
- authority: the facts and decisions it may own;
- scope: systems, milestone, environment, and audience; and
- status: proposed, approved, current, milestone-scoped, or blocked.

Do not let a document silently define facts owned by another document.

## Build A Semantic Inventory

List the information categories a section must preserve before drafting or
shortening it:

- responsibilities, ownership, and interfaces;
- invariants, decision rules, and data flow;
- guarantees, limits, and failure behavior;
- lifecycle, state transitions, and operational constraints;
- unresolved questions, evidence, and acceptance criteria.

This inventory is the completeness contract. Concision may reduce wording or
repetition, but it must not remove an included semantic category.

## Classify And Place Statements

Classify each statement as a requirement, durable design decision, milestone
decision, current behavior, open question, rationale, example, or completion
evidence. Place it in the document that owns that class.

Keep one authoritative statement for each contract. Other documents may link to
it or state only the operational consequence. Remove duplicated normative text
when a fact moves to its authority.

## Write Formal Design Content

Use direct present-tense statements for approved design behavior. Mark proposed,
milestone-scoped, and unresolved behavior explicitly. State both guarantees and
limits when omitting the limit could cause an implementation or review error.

Keep sections single-purpose. Use tables for repeated ownership or mappings,
diagrams for flow and lifecycle, and lists for independent rules. Include
rationale only when it prevents ambiguity or repeated reconsideration. Keep
historical or rejected alternatives in discussion or decision records unless
they are needed to apply the current contract.

## Preserve Meaning While Being Concise

Reduce repetition and wording, not semantic coverage. Before removing a
sentence, check whether it carries a scope qualifier, ownership boundary,
guarantee, limit, failure rule, state transition, or exception. If it does,
rewrite it more compactly or move it to the owning section instead of deleting
the meaning.

## Review Before Publishing

Run four short reviews:

1. **Completeness:** Is every item in the semantic inventory present?
2. **Authority:** Does each statement belong in this document and have a clear
   status?
3. **Consistency:** Do terminology, interfaces, lifecycle states, and
   cross-references agree?
4. **Concision:** Can repetition, narrative, or formatting be removed without
   changing the contract?

The final document should let two readers derive the same behavior without
requiring access to the drafting conversation.
