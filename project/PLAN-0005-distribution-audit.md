---
schema: "archdoc/v1"
id: PLAN-0005
title: "Distribution audit — a Linux distribution release as a ProductInstance, with size, tier, provenance and review"
short_title: "Distribution audit"
description: "Plan for using tmodel as the knowledge graph of a Linux distribution's releases. tradar measures each release (sizes, why installed, provenance, Grype findings); tmodel imports it as a ProductInstance of a Product, holds reviews of component digests, and exports per-release dashboard data. First customer: Trillium Base (Raspberry Pi 5). Accepts no DEC-*; the object-model additions need an ADR."
type: plan
category: application
status: draft
version: "0.1.0"
version_policy: "semver; MINOR = additive; version and updated move together (ARCH-0001 §9.5)"
date: "2026-12-18"
updated: "2026-12-18"
decision_makers:
  - role: sponsor
    id: nymble
reviewers: []
needs_review: true
reviewed: false
canonical_path: project/PLAN-0005-distribution-audit.md
defers_to: ARCH-0001
informs: [DEC-001b]
related: [ADR-0004, ADR-0006, ADR-0007, ADR-0008, ADR-0010, ADR-0011, ADR-0014, DL-0092, DL-0093]
agent_notes: >
  AI-drafted (Claude Code) at the sponsor's request on 2026-12-18, from a design discussion
  in the trillium-base project. The sponsor decided the split "tradar measures, tmodel models"
  the same day. Companion plans: tradar docs/plans/dist-audit.md and trillium-base
  docs/proposals/release-audit.md. Nothing here is built.
---

# PLAN-0005 — Distribution audit

**Status: draft. Nothing here is accepted.** The object-model additions in §3 are
proposals for an ADR; no `DEC-*` is accepted here.

## 1. Summary

A distribution builder wants to know, for each release: what is in it, how big each
part is, why it is there, where it came from, what known vulnerabilities it carries,
and who has reviewed it. That answer decides what stays in a slim core image and what
becomes an add-on or a data pod on another drive.

The sponsor decided on 2026-12-18: **tradar measures, tmodel models.**

- **tradar** gets a `dist` command group that measures a disk image or rootfs
  (tradar `docs/plans/dist-audit.md`). It writes Syft CycloneDX, Grype's own JSON and
  size and provenance facts.
- **tmodel** imports each release as a `ProductInstance` of the distribution's
  `Product`, one `Component` per package, holds reviews and risk, and exports the
  per-release dashboard data.
- A Claude skill, `audit-distribution`, runs both and drafts the summary and review
  proposals. Its output is proposed, never reviewed, as for every AI proposal here.

First customer: [Trillium Base](https://github.com/nymble/trillium-base), a Raspberry
Pi 5 distribution, release 0.4.0-beta.5.

## 2. What tmodel already provides

| tmodel piece | Gives | Gap |
| --- | --- | --- |
| `engine/import_sbom.py` | Product by versionless purl, ProductInstance by digest and platform, Component per purl, findings, an import report | Container images only; a disk image has no OCI purl or manifest digest |
| LinkML model (ADR-0007, ADR-0010, ADR-0011) | `Component`, `Party`, `Assertion`, `Review`, `RiskScore`, `build_composed_of` | No size, tier, why-installed or provenance level |
| `review.py`, `accept.py`, `propose.py` | Human review of proposals | `Review.reviews` ranges only on `Assertion` (DEC-001b, C1) |
| `store/` (Oxigraph, ADR-0008) | SPARQL, Turtle, JSON-LD, GraphML exports | None |
| ADR-0014 pinned catalogs | Offline, reproducible inputs | Grype DB pin per release |
| Desktop app | Reading the graph, recording reviews | No release view |

DL-0092 already showed tradar's Syft and Grype output importing cleanly, given a
digest, Grype's own JSON and a platform. `tradar dist` writes all three by design.

## 3. Proposed additions (for an ADR)

1. **Disk-image instances.** `import-sbom` accepts a distribution image as the
   ProductInstance: identity is the sha256 of the uncompressed image plus the
   platform (`linux/arm64/v8` for a Pi 5); the Product is keyed by the
   distribution's name. Release version goes in `identifiers`, not in the key.
2. **Placement slots** on the instance-to-component edge (`build_composed_of`), as a
   reified edge per ADR-0004: `installed_bytes`, `file_count`, `tier` (core, add-on,
   pod), `why_installed` (manual root, or dependency of a named Component).
3. **Provenance level** on Component: P0 unknown; P1 digest pinned; P2 signed by its
   archive; P3 built from pinned source with an attestation; P4 P2 or P3 and reviewed
   by k of n. P4 is derived from Reviews, never typed.
4. **Exposure flags** on Component in an instance: runs as root, setuid, listens on
   the network, runs as a service. These feed feasibility in the ADR-0006 vector.
5. **Review of a component digest.** Widen `Review.reviews` to a Component at a
   digest, with a review depth (diff read, tests run, licence checked, upstream
   audited). This is the edge DEC-001b item C1 asks for.
6. **Policy and verdict.** A per-tier policy (k of n reviewers, licence allow-list,
   minimum provenance) and a per-component verdict with lines integrity, provenance,
   licence, vulnerabilities, review and policy, each pass, fail or not evaluated, in
   the shape of m-of-n SPEC-0004 §10.4, ending with its limit line.

Review records are shaped so they can later be issued as signed KSA `review` and
`approve` statements (m-of-n SPEC-0002 §8) and k-of-n checked by its evaluator.

## 4. Milestones

1. **Import a disk image.** §3 item 1, with a vector from Trillium Base 0.4.0-beta.5
   once tradar milestone 1 produces it.
2. **ADR for §3 items 2 to 4,** with generated JSON Schema and SHACL (ADR-0007).
3. **Reviews of component digests** (§3 item 5) in the engine and app.
4. **Policy, verdicts and a release export:** `report.json` with the summary at the
   top, and a release view in the app (size by tier, review queue, removal candidates).

## 5. Open questions

- Is a distribution a Product family with one Product per board, or one Product?
- Does placement belong on `build_composed_of` or on a new `Placement` node?
- Who reviews for Trillium Base, and what k does core need?
- Does the tradar-to-tmodel hand-off run in CI or only in the app?
