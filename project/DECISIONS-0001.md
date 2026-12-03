---
schema: "archdoc/v1"
id: DECISIONS-0001
title: "Open decision register — everything waiting on a human"
short_title: "Decisions"
description: "The DEC-* register: status, what blocks on each, and the evidence that will settle it. Mirrors ARCH-0001 §8. An ADR accepts a decision; this file only tracks it."
type: process
category: process
status: active
version: "0.1.11"
date: "2026-09-23"
updated: "2026-11-29"
needs_review: false
reviewed: true
canonical_path: project/DECISIONS-0001.md
defers_to: ARCH-0001
---

# Open decision register

Mirrors `ARCH-0001` §8. **A `DEC-*` is accepted only by an `ADR-NNNN` file** — not
here, not in a PR body, not in a Zoom note. This tracks status and evidence.

Status: `open` · `researching` · `proposed` (an ADR is drafted) · `accepted`.

| id | question | status | blocks | evidence |
|---|---|---|---|---|
| **DEC-001a** | Core attack-path type system (first-class types + typed relations) | **accepted → ADR-0010; amended by ADR-0012** (Requirement in the core) | I2, the schema, the UI | ADR-0010; ADR-0012 + DL-0025 (mvp-02 requirements); proposed.14 + example vectors (spec/vectors/) |
| **DEC-001b** | Governed/program layer (ThreatModel, SecurityProgram/gates, GovernedView, RedundancyGroup, `Requirement.conformance_status`). Requirement itself moved to the core by ADR-0012 | open | DEC-001b follow-up ADR; #19 audit, DEC-002 | DL-0020 critique (C1/C2/M1/M2/M4/M5 blockers) |
| **DEC-002** | Encoding/serialization; which existing formats we import (and export) | **accepted → ADR-0007** | schema, vectors, MAP-* | ADR-0007 (LinkML IDL; import OTM/STIX 2.1; export JSON-LD/Turtle/GraphML/CSV); RPT-0015 |
| **DEC-003** | Risk-metric scheme: CVSS / custom / ISO 21434 / Common Criteria / composite | **accepted → ADR-0006** | I4 risk, R-011…R-013 | ADR-0006 (composite vector; 21434 Table-1; CC display-only); proposed.10/DL-0011 |
| **DEC-004** | KG substrate — **RDF vs LPG implementation of the local working store** (narrowed by ADR-0004; logical model is edge-rich either way) | **accepted → ADR-0008** | I3, R-018…R-021 | ADR-0008 (Oxigraph embedded RDF, behind the ADR-0004 façade); #50 |
| **DEC-005** | MVP scope — what the early-Dec demo demonstrates | **accepted → ADR-0002** | everything downstream | ADR-0002 (Option A, multi-product/≥2-domain) |
| **DEC-006** | UI stack and interaction model for the graphical threat model | **accepted → ADR-0003** | I3 | ADR-0003 (Path A); RPT-0012, APP-0001 |
| **DEC-007** | Relationship to `tradar`: reuse / wrap / greenfield | **accepted → ADR-0001** | I2, I3 | ADR-0001 (radar/tmodel split) |
| **DEC-008** | CWE/NVD integration: live vs cached mirror; automation | proposed → ADR-0014 | I2, I4, R-010 | ADR-0014 (proposed); DL-0064; #259 |
| **DEC-009** | Generic-threat → product / product-family mapping; mitigation lifecycle | open | I4, R-020, R-021 | RPT-0001, ARCH-0001 §7; ADR-0012 gives a core Requirement + `applies_to_family` / `Mitigation.stated_as` hook (no ProductFamily class yet) |
| **DEC-010** | Implementation stack & language for the application (GUI + backend + CLI) | **accepted → ADR-0003 (+ ADR-0009)** | I3 build | ADR-0003 (Path A) + ADR-0009 (engine language split: Python brain + Rust store/hot-paths); RPT-0012, APP-0001 |
| **DEC-011** | Storage & edge model — file canonical SoT, edge-rich logical invariant, local embedded working store, derived export | **accepted → ADR-0004** | I-App build; narrows DEC-004 | ADR-0004; #50 |

## Priority

**Both Week-0-gate decisions are accepted:** DEC-007 (ADR-0001, radar/tmodel split) and DEC-005 (ADR-0002, MVP scope). They set MVP scope and how much of
tradar we reuse — everything else sizes off them. The rest are informed by
RPT-0001 and taken across I2–I4 as the evidence lands.

**Stack decided (2026-10-01):** DEC-006 and DEC-010 accepted → ADR-0003 (Path A). The
substrate (DEC-004) and the commercial-viz filter (A-044) are deliberately kept open
behind adapters so slice work can start without pre-empting them.

**Storage/edges pinned (2026-10-01):** DEC-011 accepted → ADR-0004 (file canonical SoT +
edge-rich logical model + local embedded working store + derived export). This **narrows**
DEC-004 to the working-store engine pick.

**Decision sweep (2026-10-08):** DEC-002 → ADR-0007 (LinkML IDL + committed interchange),
DEC-003 → ADR-0006 (composite risk vector), DEC-004 → ADR-0008 (Oxigraph/RDF working store);
DEC-010 refined by ADR-0009 (engine language split). **Still open:** DEC-001 (object model —
gated on #104 Stage 2/3), DEC-008 (CWE/NVD: proposed → ADR-0014, see Catalogs below), DEC-009
(threat→product / mitigation-lifecycle — depends on DEC-001).

**Catalogs (2026-11-23):** DEC-008 is `proposed` → ADR-0014 (cached pinned mirror), and the sponsor decides it
(PROC-0001 §5). Until then the team works this way (@Clovier, 2026-11-23): the app ships the pinned copies, and a newer
catalog release reaches the app only through a new pull request that moves its pin.

**Object-model split (2026-10-12):** DEC-001 is split — **DEC-001a accepted → ADR-0010** (the core
attack-path type system), **DEC-001b open** (the governed/program layer: ThreatModel, SecurityProgram
+ gates, Requirement, GovernedView, RedundancyGroup), held pending the proposed.14 adversarial
critique (DL-0020: C1 conformance/approval mechanization, C2 approval-digest binding, M1 edge
integrity, M2 GovernedArtifact mixin + renderer, M4 exercise-or-drop GovernedView/Checkpoint, M5
author/origin). DEC-009 now depends on DEC-001b's Requirement.

**Requirement moved to the core (2026-10-26):** sponsor decision → **ADR-0012** amends DEC-001a.
`Requirement` (kind, text origin, source clause, refines / derived_from / conflicts_with /
maps_to, addresses, satisfied_by, applies_to / applies_to_family) and `Mitigation.stated_as`
are core; a generic family mitigation is stated as a requirement. DEC-001b keeps the rest of
the governed layer and `Requirement.conformance_status`. DEC-009 now builds on the core
Requirement rather than DEC-001b's.
