# Local OWL reasoning bridge

This component loads the actual WineLearning.owl with OWLAPI and evaluates Manchester class expressions with HermiT. It contains no SQL and does not hardcode derived wine classes.

## Run

```powershell
& .\build.ps1
java -Xmx1024m -Dfile.encoding=UTF-8 -cp '.\classes;.\lib\*' WineReasonerBridge
```

The parent Python service should use absolute classpath components and `subprocess.Popen` with UTF-8 stdin/stdout, sending one JSON object per line. Keep the process alive for successive queries. Drain stderr to a log file; it is not the protocol. Stop by closing stdin. Every request must have an `action`; `id` is echoed.

```json
{"id":"1","action":"load","ontology_path":"F:\\ontology\\ontologystresult\\WineLearning.owl","facts":[{"kind":"type","subject":"https://example.org/wine-learning#DemoRed2022","class":"Wine"},{"kind":"object","subject":"https://example.org/wine-learning#DemoRed2022","property":"hasColor","object":"https://example.org/wine-learning#Red"},{"kind":"data","subject":"https://example.org/wine-learning#DemoRed2022","property":"wineName","value":"示例红酒","datatype":"string"}]}
{"id":"2","action":"query","expression":"RedWine"}
{"id":"3","action":"describe"}
{"id":"4","action":"inspect","subject":"https://example.org/wine-learning#DemoRed2022"}
```

Success envelope: `{"id":"2","ok":true,"result":{...}}`.
Error envelope: `{"id":"2","ok":false,"error":{"code":"...","message":"..."}}`.

### Actions

- `ping`: service name, engine, loaded flag.
- `load`: replaces class, object and data assertions in the source OWL with supplied facts, preserving schema, restrictions, enumerations, distinct-individual axioms and annotations. Returns `consistent`, `ontology_hash` (SHA-256 of actual file bytes), `profile`, `instance_count`, `fact_count`, `elapsed_ms`, and catalog arrays (`classes`, `object_properties`, `data_properties`; also a `catalog` object). An inconsistent snapshot is loaded but cannot be queried. Fix it and reload.
- `query`: parses a Manchester expression using vocabulary actually loaded from OWL. Returns `expression`, `normalized_expression`, sorted full-IRI `instances`, `count`, `ontology_hash`, `elapsed_ms`. Results mean logically entailed membership, not closed-world absence. Unknown class/property names return errors.
- `describe`: current catalog with real OWL definitions and Chinese comments. Each item has `name`, `iri`, `label`, `chinese_name` when present, `comment`, `definition`; classes have `definitions` and `superclasses`; properties have `domains`, `ranges` and characteristics.
- `inspect`: subject full IRI, asserted and inferred types, asserted facts and inferred named-object values. These are observations from the reasoner, not a minimal formal proof. The Python service can combine them with actual catalog definitions and source database edges for a readable explanation.

`facts` support `type`, `object`, and `data`; data datatypes are `string`, `integer`, `decimal`. Omit missing SQL values. Existing schema names may be their short names or full IRIs. Subjects/objects must use absolute HTTP(S) or URN IRIs. Newly added named classes in OWL are discovered automatically on reload.

## Operating constraints

- The OWL and dependency jars are entirely local. External imports, XML DTDs and entities are rejected. The source OWL is never modified.
- The Python host must serialize bridge calls and enforce a process timeout. HermiT is configured for a 60-second reasoner timeout; arbitrary complex OWL queries can still be expensive, and the host should restart on timeout.
- The bridge trusts the local file path selected by the host. Do not expose a user-controlled arbitrary path through an unauthenticated HTTP endpoint.
- `DifferentIndividuals` and OWL open-world semantics are preserved. Missing color is not a validation failure; two asserted distinct colors violate the original functional property and distinctness constraints.
- All copied JAR files retain their upstream licenses and notices. They are local copies from the user's Protégé distribution, not a newly licensed proprietary component. Java source is compiled with JDK 17.

## Verification

`test_bridge.py` reads delivered CSV files without changing MySQL. It tests all five ontology-relevant database baselines, inverse relationships, unknown information, error recovery, a new OWL class introduced without code changes, and an inconsistent-color case. `validation_report.json` contains actual timings. Database-only numeric filtering is intentionally tested in the parent Python service, not in this OWL bridge.
