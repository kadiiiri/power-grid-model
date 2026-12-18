<!--
SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>

SPDX-License-Identifier: MPL-2.0
-->

# Code generation: schema tool comparison

Four schema tools were tried as the source of truth of the code generation, each on its own branch on top of this
one: `codegen/linkml`, `codegen/pkl`, `codegen/protobuf` and `codegen/flatbuffers`. All of them regenerate every C,
C++ and Python file of the repository byte-for-byte identically, and produce the same Java data model, Kotlin and
Rust output as this branch (`code_gen.py --targets all`: 152 files, diffed).

**Recommendation: LinkML**, with Pkl as runner-up. Most of the value is in this branch's tool-agnostic core, which
already works with the plain JSON. A tool adds authoring comfort, validation, documentation and an ecosystem.
None of the four describes API operations well. That matters if the calculator layer (C API functions, options) is
to be generated per language later, and is the point to compare against TypeSpec.

## Pros and cons

| Option | Pros | Cons | Fit for PGM |
| --- | --- | --- | --- |
| **LinkML** | Built for data models: inheritance (`is_a`), typed attributes, enums, deprecation are native concepts. pip-only (`linkml-runtime`), so it fits the uv/Python toolchain with no extra binary. Readable YAML, close to today's JSON. Doc generator could produce the attribute tables in `components.md`. Can validate data against the schema (e.g. PGM JSON input files). Own generators for 9 targets, incl. docs and pydantic. | PGM details (C++ type, symmetry, error code values) are untyped annotations, checked by our code, not LinkML. Enums have no numeric values (kept as annotations). Full `linkml` package is heavy (~900 lines in `uv.lock`, only for `--native`). Some LinkML generators mishandle `typeof`. Describes data only, not API operations. | **Best fit** |
| **Pkl** | Strongest validation: type constraints reject a wrong error code value, out-of-range enum value or duplicate component when the schema is evaluated. Real classes with `extends` and doc comments. Typed references (datasets point at the classes themselves). Smallest frontend (99 lines). Native Java/Kotlin generators. | Needs a separate `pkl` binary (no pip package), downloaded in CI. A language few C++/Python contributors know. Enum value names written twice (typealias and annotation). No generic classes, so symmetry is an annotation. Native output needs Pkl's runtime libraries. | Runner-up |
| **Protocol Buffers** | Widely known. pip-only (`protobuf`, `grpcio-tools`). protoc checks references between messages, enums and options. Native generators for C++, Java, Kotlin, Python, Rust. | A serialization format: no inheritance, no int8, no "1 or 3 doubles" type, so meaning lives in custom options. Field numbers required but meaningless. Enum values need their enum name as prefix (package-level scoping). Descriptions are only comments. Suggests a wire format PGM doesn't use. | Poor fit |
| **FlatBuffers** | Most native generators (12 languages). Real `int8`/`uint32` enums. `bool` type. Error code base type derived from the value, nothing stored twice. | Reflection sorts tables and enum values, so order is rebuilt with extra unions, an `Enums` table and a value-order rule. flatc rejects duplicate enum values (`ControlSide` split in two). Needs the `flatc` binary in CI. Hand-written reader for flatc's binary schema is the most fragile code of all options. Largest frontend (504 lines). | Not recommended |
| **JSON (this branch, no tool)** | No new dependency or language. Already generates everything, byte-identical, including the Java model. Simplest to review. | No validation beyond `model.py`. No editor support or docs generation. Grouped/nested JSON gets unwieldy as the schema grows. No ecosystem to lean on. | Solid fallback |

## At a glance

✓ good, ~ partly, ✗ poor.

| Criterion | LinkML | Pkl | Protobuf | FlatBuffers | JSON |
| --- | --- | --- | --- | --- | --- |
| Expresses the model natively (inheritance, enums, deprecation) | ✓ | ✓ | ✗ | ✗ | ~ |
| Install: pip only, no extra binary | ✓ | ✗ | ✓ | ✗ | ✓ |
| Validation by the tool itself | ~ | ✓ | ~ | ✗ | ✗ |
| Readable for C++/Python contributors | ✓ | ~ | ✓ | ~ | ✓ |
| Keeps declaration order without workarounds | ✓ | ✓ | ✓ | ✗ | ✓ |
| Extras beyond code generation (docs, data validation) | ✓ | ~ | ✗ | ✗ | ✗ |
| Useful native generators for PGM | ~ (docs) | ✗ | ✗ | ✗ | ✗ |
| Could describe API operations (future calculator layer) | ✗ | ~ | ~ (`service`) | ✗ | ✗ |

Tried with LinkML 1.12.1, Pkl 0.33.1, protobuf 7.37 (protoc 35 and 37) and FlatBuffers 26.12.11.
