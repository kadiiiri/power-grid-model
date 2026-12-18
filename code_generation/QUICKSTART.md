<!--
SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>

SPDX-License-Identifier: MPL-2.0
-->

# Code generation: quick start (`codegen/linkml`)

The source of truth is a [LinkML](https://linkml.io) schema: YAML files in `code_generation/schema/`, read with `linkml-runtime`. It builds on `codegen/core` (frontend → model → templates, see [README.md](README.md)) and generates
the same files: the C, C++ and Python files of the repository stay byte-for-byte identical to `main`.

## Run it

```shell
uv sync --group code-generation

# regenerate the C, C++ and Python files of the repository (this is what CI checks)
uv run code_generation/code_gen.py

# generate the Java data model, error codes and enums into code_generation/build/java (ignored by git)
uv run code_generation/code_gen.py --targets java

# generate every language into a directory of your choice, e.g. to compare branches
uv run code_generation/code_gen.py --targets all --output-dir /tmp/pgm-generated

# list the frontends (schema languages) and targets (languages)
uv run code_generation/code_gen.py --list

# compile the generated Java (JDK 17 or later)
javac -d /tmp/pgm-java $(find code_generation/build/java -name '*.java')

# LinkML's own generators (cpp, doc, go, java, json-schema, protobuf, python, rust, typescript) need the
# full linkml package; they write to code_generation/build/native/<language>
uv sync --group code-generation-native
uv run code_generation/code_gen.py --native java rust doc
```

## Change the model

Edit the schema, run `code_gen.py` and commit the regenerated files. Check the schema with `linkml-lint code_generation/schema/power_grid_model.yaml` (from the `code-generation-native` group).

| File in `code_generation/schema/` | Contents |
| --- | --- |
| `power_grid_model.yaml` | entry point: imports the others, documents the conventions |
| `types.yaml` | the C++ attribute types as LinkML types (`cpp_type` annotation), and the value class `ThreePhase` |
| `enums.yaml` | enums used as attribute type, with the C++ value as annotation `value` |
| `input.yaml`, `update.yaml`, `output.yaml` | attribute classes (`is_a`, inline `attributes`), and their asymmetric variants (`asymmetric_variant_of`) |
| `datasets.yaml` | datasets: classes whose attributes are the components |
| `error_codes.yaml` | enum `ErrorCode` and the exception mappings (enum `CoreException`) |

## What is generated, compared with `main`

"Same" means byte-for-byte identical to the files on `main`.

| Output | `main` (Jinja + JSON) | This branch |
| --- | --- | --- |
| C++ attribute structs (`input/update/output.hpp`) | yes | same |
| C++ meta data (`meta_gen/*.hpp`) and layout static asserts | yes | same |
| C++ `PowerGridErrorCode` and its static asserts | yes | same |
| C API `error_codes.h` and `dataset_definitions.h/.cpp` | yes | same |
| C++ API `throw_coded_error` | yes | same |
| Python `dataset_definitions.py` and `error_codes.py` | yes | same |
| Generated C++ and Python test files | yes | same |
| Java data model: a record per component of `input` (22), `update` (21) and the output datasets (65), 5 dataset records | no | new (`--targets java`), compiles |
| Java enums with native values (`LoadGenType`, ...) and `ThreePhase` | no | new |
| Java `ErrorCode`, exception hierarchy, name enums | no | new |
| Kotlin and Rust: error codes and name enums | no | new (`--targets kotlin rust`), not compiled |
| Choosing outputs | file name patterns | `--targets`, `--output-dir`, `--list`, `--native` |

## How LinkML describes the model, compared with `main`

|  | `main` (JSON) | This branch (LinkML) |
| --- | --- | --- |
| Source of truth | 5 JSON files in `data/` | 8 LinkML YAML files in `schema/` |
| Needs | `jinja2`, `dataclasses_json` | as `main`, plus `linkml-runtime`; `linkml` for `--native` |
| Base class | `base` field | `is_a` |
| Descriptions | `description` field | `description:` |
| C++ attribute types | `data_type` string | LinkML types with annotation `cpp_type` |
| Enums (`LoadGenType`, ...) | not in the data (hand-written in `enum.hpp` and `enum.py`) | LinkML enums; C++ value as annotation `value`, LinkML's `deprecated:` |
| Booleans (`status`, `energized`) | not marked (plain `IntS`) | type `IntSBoolean` (`typeof: boolean`, `cpp_type: IntS`) |
| Symmetry templating | `is_template` field | annotation `is_template` |
| Datasets, deprecated components | `dataset_definitions.json`, `deprecated` field | classes in `datasets.yaml`, multivalued attributes, LinkML's `deprecated:` |
| Error codes, exception mappings | `error_codes.json` | enum `ErrorCode` (`is_a` = base type), enum `CoreException` |
| Checked when the schema is read | error code hierarchy (`code_gen.py`) | LinkML: references to classes, types and enums; the frontend: annotations; `model.py`: hierarchy, base classes, symmetry |
| The tool's own generators (`--native`) | none | cpp, doc, go, java, json-schema, protobuf, python, rust, typescript (serialization-style classes; `doc` is useful; Java: see [NATIVE_JAVA.md](NATIVE_JAVA.md)) |
