<!--
SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>

SPDX-License-Identifier: MPL-2.0
-->

# Code generation: quick start (`codegen/pkl`)

The source of truth is a [Pkl](https://pkl-lang.org) schema: Pkl modules in `code_generation/schema/`, evaluated with the `pkl` CLI; `export.pkl` renders it as JSON for the frontend. It builds on `codegen/core` (frontend → model → templates, see [README.md](README.md)) and generates
the same files: the C, C++ and Python files of the repository stay byte-for-byte identical to `main`.

## Run it

```shell
uv sync --group code-generation

# the pkl CLI (one native binary): put it on the PATH or set PKL
curl -L -o ~/.local/bin/pkl https://github.com/apple/pkl/releases/download/0.33.1/pkl-linux-amd64
chmod +x ~/.local/bin/pkl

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

# Pkl's own Java and Kotlin generators (executable jars from the Pkl releases, need Java 17+);
# they write to code_generation/build/native/<language>
PKL_CODEGEN_JAVA=/path/to/pkl-codegen-java PKL_CODEGEN_KOTLIN=/path/to/pkl-codegen-kotlin \
    uv run code_generation/code_gen.py --native java kotlin
```

## Change the model

Edit the schema, run `code_gen.py` and commit the regenerated files. Format the schema with `pkl format -w code_generation/schema`; CI checks it.

| File in `code_generation/schema/` | Contents |
| --- | --- |
| `AttributeClasses.pkl` | base module: attribute types, the enums (`@CppEnum`), `ThreePhase` |
| `Annotations.pkl` | the annotations (`@CppType`, `@CppEnum`, `@Symmetric`, `@Asymmetric`) |
| `Input.pkl`, `Update.pkl`, `Output.pkl` | attribute classes as Pkl classes (`extends`, `///` docs) |
| `DatasetDefinitions.pkl`, `dataset_definitions.pkl` | dataset types and the datasets |
| `Datasets.pkl` | the datasets as classes with a list per component, for `--native` (checked against `dataset_definitions.pkl`) |
| `ErrorCodes.pkl`, `error_codes.pkl` | error code types (with constraints) and the error codes |
| `export.pkl` | renders the schema as JSON in the shape of the IR |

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

## How Pkl describes the model, compared with `main`

|  | `main` (JSON) | This branch (Pkl) |
| --- | --- | --- |
| Source of truth | 5 JSON files in `data/` | 9 Pkl modules in `schema/` |
| Needs | `jinja2`, `dataclasses_json` | as `main`, plus the `pkl` CLI (0.33.1); `pkl-codegen-java/-kotlin` and Java 17+ for `--native` |
| Base class | `base` field | `extends` |
| Descriptions | `description` field | `///` doc comments |
| C++ attribute types | `data_type` string | Pkl types and typealiases with `@CppType` |
| Enums (`LoadGenType`, ...) | not in the data (hand-written in `enum.hpp` and `enum.py`) | typealias of string literals with a `@CppEnum` annotation (value, description, deprecation) |
| Booleans (`status`, `energized`) | not marked (plain `IntS`) | Pkl's `Boolean` |
| Symmetry templating | `is_template` field | a `@Symmetric` and an `@Asymmetric` variant of the class (`RealValue` / `AsymRealValue`) |
| Datasets, deprecated components | `dataset_definitions.json`, `deprecated` field | typed data referring to the classes themselves |
| Error codes, exception mappings | `error_codes.json` | typed objects, `base` as an object reference; `exceptions` mapping |
| Checked when the schema is read | error code hierarchy (`code_gen.py`) | Pkl type constraints: error code value against its base, duplicate components, int8 enum values, class references; then `model.py` |
| The tool's own generators (`--native`) | none | java, kotlin (see [NATIVE_JAVA.md](NATIVE_JAVA.md)) |
