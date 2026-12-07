# tmodel import-sbom report

## Inputs

- SBOM `python-3.13-alpine.cdx.json`: sha256:25e07baf0c7b40c0b4250819a9f7a39e7768ce2d29a95b2196da75baf8d64bfb, 448968 bytes. CycloneDX 1.7 from syft 1.52.0, serial urn:uuid:9bf2b31b-f55b-4040-8d8e-c513b365c417, made 2026-12-06T20:36:34Z.
- Scan `python-3.13-alpine.grype.json`: sha256:fd4cd0ef589dae2a1ad66ac589aa922614b4235801a94ea968624a976a51f479, 175280 bytes. Grype 0.119.0, vulnerability database v6.1.10 built 2026-11-25T06:22:21Z; scanned 2026-12-06T20:36:38Z.
- Image: python, digest sha256:9ef1a599f863231c3d91e941389bfdc4a2d6070557243d54df1a4e57015b960e. Platform: linux/arm64/v8, from --platform. The SBOM does not say whether the digest is a platform manifest's or an index's, which every platform of a release shares, so the build is keyed by the two (R-ID-1).
- The packages fit the platform: 28 Components built for arm64 (arch=aarch64).
- The scan names the image python and image id 8f3aef2d7b245ab8, this SBOM's root bom-ref: Grype read this SBOM.
- Grype's distro is alpine 3.24.4, as the SBOM's operating system says.

## Written to `original.yaml`

1 Product, 1 ProductInstance, 33 Components, 33 Vulnerabilities, 24 Weaknesses, 6 Parties and 83 Assertions (47 package matches, 36 CWE links). Every Assertion is proposed, and no Review is recorded (R-018). No assets, trust boundaries, data flows, threats, attack paths or mitigations: add them by hand or with `tmodel propose` (Table 6f).

## What the SBOM held

- 903 component entries: 7 application, 865 file, 30 library, 1 operating-system.
- 33 Components written.
- 53 dependency edges written as `uses_component`.

## What the scan held

- 47 matches on 8 of the 33 Components.
- 33 Vulnerabilities: 33 CVEs and 0 without a CVE.
- A part with no match is not proven safe: a scan finds only known vulnerabilities in the parts it can name, and an SBOM can miss parts.

## Left out, with counts

- 426 SBOM component properties other than syft:cpe23 (no slot)
- 865 SBOM file entries (R-ID-4: content identity is post-MVP)

## Repeated in the inputs, written once

- 28 CWE entries that repeat a link already written
- 5 identifiers that entries recorded as one Component share
- 11 ids a match names more than once (one Vulnerability each)

## SBOM entries recorded as one Component

- application/Simple Launcher@1.1.0.14 (Simple Launcher): 6 entries

## Fields, and where they went

Every field of each file by its path (`a.b` is field b of a, and `a[]` each item of list a), how often it occurs, and where it went. A field whose whole value is left out is counted with the values it holds. Where it went is for the entries and matches the import keeps: file entries, and the matches listed above as left out, are left out whole.

- SBOM:
  - `$schema` (1): left out: the JSON schema's URL
  - `bomFormat` (1): checked: CycloneDX
  - `components` (1): see the fields inside it
  - `components[].author` (1): left out: an author is not a supplier (Table 6c)
  - `components[].bom-ref` (903): joins dependencies to Components
  - `components[].cpe` (37): Component.identifiers
  - `components[].description` (30): Component.description; left out where it is blank (counted above) or where entries recorded as one Component disagree (listed above)
  - `components[].externalReferences` (29, holding 60 values): left out: no slot
  - `components[].hashes` (865, holding 3460 values): left out: content identity is post-MVP (R-ID-4)
  - `components[].licenses` (29, holding 33 values): left out: no slot
  - `components[].name` (903): Component.name
  - `components[].properties` (38): see the fields inside it
  - `components[].properties[].name` (553): read, to find Syft's syft:cpe23 CPEs
  - `components[].properties[].value` (553): a syft:cpe23 value goes in Component.identifiers; the other properties are left out, counted above
  - `components[].publisher` (28): left out: a publisher or maintainer is not a supplier (Table 6c)
  - `components[].purl` (31): Component.identifiers, and the Component's key: the purl, normalized, with its qualifiers (R-ID-3); its arch qualifier is checked against the platform
  - `components[].swid` (1, holding 3 values): left out: no slot in this mapping
  - `components[].type` (903): Component.component_kind (A3); file entries are left out (R-ID-4)
  - `components[].version` (38): Component.version and the name, checked against the purl's version
  - `dependencies` (1): see the fields inside it
  - `dependencies[].dependsOn` (23, holding 53 values): Component.uses_component, dependent to dependency (R-EDGE-1, R-EDGE-3); an edge from the image, to or from an entry that is not a Component, or from a Component to itself is left out, counted above
  - `dependencies[].ref` (23): the dependent Component
  - `metadata` (1): see the fields inside it
  - `metadata.component` (1): see the fields inside it
  - `metadata.component.bom-ref` (1): matched against dependencies[].ref and the scan's image id
  - `metadata.component.name` (1): Product.name and the versionless purl in Product.identifiers (R-ID-2); a digest in it is checked against the version
  - `metadata.component.type` (1): checked: container
  - `metadata.component.version` (1): ProductInstance.version and identifiers; with the platform, the ProductInstance's key and id (R-ID-1)
  - `metadata.timestamp` (1): the ProductInstance description and the model's header
  - `metadata.tools` (1): see the fields inside it
  - `metadata.tools.components` (1): see the fields inside it
  - `metadata.tools.components[].author` (1): left out: the tool's maker (no slot)
  - `metadata.tools.components[].name` (1): checked: Syft
  - `metadata.tools.components[].type` (1): left out: the tool's kind of component
  - `metadata.tools.components[].version` (1): Syft's: the model's header and this report (R-PROV-1); another tool's is left out
  - `serialNumber` (1): the model's header and this report (R-PROV-1: evidence, never a key)
  - `specVersion` (1): checked: 1.7
  - `version` (1): left out: the BOM's revision number
- Scan:
  - `descriptor` (1): see the fields inside it
  - `descriptor.configuration` (1, holding 122 values): left out: Grype's settings
  - `descriptor.db` (1): see the fields inside it
  - `descriptor.db.providers` (1, holding 54 values): left out: each provider's capture time (R-PROV-2 asks for them; no slot yet)
  - `descriptor.db.status` (1): see the fields inside it
  - `descriptor.db.status.built` (1): Assertion.generated_by (R-PROV-2); checked: not after the scan
  - `descriptor.db.status.from` (1): left out: where the database was downloaded from
  - `descriptor.db.status.path` (1): left out: a local path
  - `descriptor.db.status.schemaVersion` (1): Assertion.generated_by (R-PROV-2)
  - `descriptor.db.status.valid` (1): checked: not false
  - `descriptor.name` (1): checked: grype
  - `descriptor.timestamp` (1): Assertion.asserted_at, in UTC
  - `descriptor.version` (1): checked: a release version; Assertion.generated_by (R-PROV-2)
  - `distro` (1): see the fields inside it
  - `distro.idLike` (1, holding 1 value): left out: no slot
  - `distro.name` (1): this report, beside the SBOM's operating system
  - `distro.version` (1): this report, beside the SBOM's operating system
  - `matches` (1): see the fields inside it
  - `matches[].artifact` (47): see the fields inside it
  - `matches[].artifact.cpes` (47, holding 192 values): left out: the Component has the SBOM's CPEs
  - `matches[].artifact.id` (47): orders twins, matches that say one finding, so a rescan keeps their ids; the join is by purl, not by ref (R-MATCH-2)
  - `matches[].artifact.language` (47): left out: no slot
  - `matches[].artifact.licenses` (47, holding 39 values): left out: no slot
  - `matches[].artifact.locations` (47, holding 165 values): left out: content identity is post-MVP (R-ID-4)
  - `matches[].artifact.metadata` (39, holding 39 values): left out: no slot
  - `matches[].artifact.metadataType` (39): left out: no slot
  - `matches[].artifact.name` (47): checked against the Component's name
  - `matches[].artifact.purl` (47): joins the match to its Component (R-MATCH-2)
  - `matches[].artifact.type` (47): left out: the Component has it
  - `matches[].artifact.upstreams` (47, holding 39 values): left out: no slot
  - `matches[].artifact.version` (47): checked against the Component's version
  - `matches[].matchDetails` (47): see the fields inside it
  - `matches[].matchDetails[].fix` (28, holding 28 values): left out: no slot (Table 6)
  - `matches[].matchDetails[].found` (56): see the fields inside it
  - `matches[].matchDetails[].found.cpes` (44, holding 44 values): left out: no slot (R-MATCH-1)
  - `matches[].matchDetails[].found.versionConstraint` (56): the Assertion's description, as written (R-RANGE-1)
  - `matches[].matchDetails[].found.vulnerabilityID` (56): left out: the match's own id says it
  - `matches[].matchDetails[].matcher` (56): the Assertion's description
  - `matches[].matchDetails[].searchedBy` (56): see the fields inside it
  - `matches[].matchDetails[].searchedBy.cpes` (44, holding 44 values): left out: the search key (no slot, R-MATCH-1)
  - `matches[].matchDetails[].searchedBy.distro` (12, holding 24 values): left out: the search key (no slot, R-MATCH-1)
  - `matches[].matchDetails[].searchedBy.namespace` (56): the Assertion's description
  - `matches[].matchDetails[].searchedBy.package` (56, holding 112 values): left out: the Component has the package
  - `matches[].matchDetails[].type` (56): Assertion.confidence (R-MATCH-1) and its description
  - `matches[].relatedVulnerabilities` (47): see the fields inside it
  - `matches[].relatedVulnerabilities[].cvss` (11, holding 75 values): left out: no slot (Table 6)
  - `matches[].relatedVulnerabilities[].cwes` (11): see the fields inside it
  - `matches[].relatedVulnerabilities[].cwes[].cve` (11): the Vulnerability of an instance_of Assertion (R-CWE-1); an entry for an id that is not a Vulnerability here is left out, counted above
  - `matches[].relatedVulnerabilities[].cwes[].cwe` (11): the Weakness of an instance_of Assertion; placeholders, and entries that name no CWE, are left out, counted above
  - `matches[].relatedVulnerabilities[].cwes[].source` (11): the instance_of Assertion's asserted_by, a Party (R-CWE-1)
  - `matches[].relatedVulnerabilities[].cwes[].type` (11): the instance_of Assertion's description (NVD's Primary or Secondary)
  - `matches[].relatedVulnerabilities[].dataSource` (11): left out: no slot
  - `matches[].relatedVulnerabilities[].description` (11): Vulnerability.description
  - `matches[].relatedVulnerabilities[].epss` (11, holding 44 values): left out: no slot (Table 6)
  - `matches[].relatedVulnerabilities[].id` (11): Vulnerability.catalog_ref (a CVE), or alias_ids beside the CVE it names; an id the scan pairs with more than one Vulnerability is listed above, not written
  - `matches[].relatedVulnerabilities[].namespace` (11): picks a description when records differ; otherwise left out (the match's namespace is in its Assertion)
  - `matches[].relatedVulnerabilities[].severity` (11): left out: no slot (ADR-0006 rates risk; RPT-0004 Table 6)
  - `matches[].relatedVulnerabilities[].urls` (11, holding 41 values): left out: ids inside URLs are never read
  - `matches[].vulnerability` (47): see the fields inside it
  - `matches[].vulnerability.advisories` (47): left out: no slot
  - `matches[].vulnerability.cvss` (47, holding 373 values): left out: no slot (Table 6)
  - `matches[].vulnerability.cwes` (47): see the fields inside it
  - `matches[].vulnerability.cwes[].cve` (53): the Vulnerability of an instance_of Assertion (R-CWE-1); an entry for an id that is not a Vulnerability here is left out, counted above
  - `matches[].vulnerability.cwes[].cwe` (53): the Weakness of an instance_of Assertion; placeholders, and entries that name no CWE, are left out, counted above
  - `matches[].vulnerability.cwes[].source` (53): the instance_of Assertion's asserted_by, a Party (R-CWE-1)
  - `matches[].vulnerability.cwes[].type` (53): the instance_of Assertion's description (NVD's Primary or Secondary)
  - `matches[].vulnerability.dataSource` (47): left out: no slot
  - `matches[].vulnerability.description` (36): Vulnerability.description
  - `matches[].vulnerability.epss` (47, holding 188 values): left out: no slot (Table 6)
  - `matches[].vulnerability.fix` (47, holding 126 values): left out: no slot (Table 6)
  - `matches[].vulnerability.id` (47): Vulnerability.catalog_ref (a CVE), or alias_ids beside the CVE it names; an id the scan pairs with more than one Vulnerability is listed above, not written
  - `matches[].vulnerability.namespace` (47): picks a description when records differ; otherwise left out (the match's namespace is in its Assertion)
  - `matches[].vulnerability.risk` (47): left out: Grype's risk number, not a tmodel risk (ADR-0006)
  - `matches[].vulnerability.severity` (47): left out: no slot (ADR-0006 rates risk; RPT-0004 Table 6)
  - `matches[].vulnerability.urls` (47, holding 184 values): left out: ids inside URLs are never read
  - `source` (1): see the fields inside it
  - `source.target` (1): see the fields inside it
  - `source.target.architecture` (1): the platform, when not empty (Grype leaves it empty when it read an SBOM): checked against --platform; the ProductInstance's key, id, name and purl (R-ID-1)
  - `source.target.config` (1): left out: no slot
  - `source.target.imageID` (1): checked: the SBOM's root bom-ref, when Grype read an SBOM; this report
  - `source.target.imageSize` (1): left out: no slot
  - `source.target.layers` (1): left out: content identity is post-MVP (R-ID-4)
  - `source.target.manifest` (1): left out: no slot
  - `source.target.manifestDigest` (1): checked: the SBOM's digest (R-ID-1)
  - `source.target.mediaType` (1): left out: no slot
  - `source.target.os` (1): the platform, when not empty (Grype leaves it empty when it read an SBOM): checked against --platform; the ProductInstance's key, id, name and purl (R-ID-1)
  - `source.target.repoDigests` (1): this report (the index digest, when Grype read it; no slot yet)
  - `source.target.tags` (1): this report (R-ID-1 keeps tags beside the digest; no slot yet)
  - `source.target.userInput` (1): checked: the SBOM's repository (R-ID-2); this report
  - `source.type` (1): checked: image

## Next

Check the model against the schema:

    linkml-validate -s spec/vectors/example-container-proposed.linkml.yaml -C ExampleModelProposed original.yaml
