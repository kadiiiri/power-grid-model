<!--
SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>

SPDX-License-Identifier: MPL-2.0
-->

# Code generation: quick start (`codegen/protobuf`)

The source of truth is a [Protocol Buffers](https://protobuf.dev) schema: `.proto` files in `code_generation/schema/`, compiled with the protoc of `grpcio-tools`. Nothing is serialized with protobuf; the field numbers carry no meaning. It builds on `codegen/core` (frontend → model → templates, see [README.md](README.md)) and generates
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

# protoc's own generators (cpp, java, kotlin, python, rust) need the full protoc from
# https://github.com/protocolbuffers/protobuf/releases; they write to code_generation/build/native/<language>
PROTOC=/path/to/protoc uv run code_generation/code_gen.py --native java kotlin
```

## Change the model

Edit the schema, run `code_gen.py` and commit the regenerated files. protoc reports errors in the schema when `code_gen.py` compiles it.

| File in `code_generation/schema/` | Contents |
| --- | --- |
| `pgm_options.proto` | custom options for what protobuf cannot express |
| `enums.proto` | enums used as attribute type (values prefixed with the enum name, e.g. `LOAD_GEN_TYPE_CONST_POWER`) |
| `three_phase.proto` | `ThreePhase`, the value of an asymmetric attribute |
| `input.proto`, `update.proto`, `output.proto` | attribute classes, one message each (`Sym`/`Asym` pair for a symmetry template), base fields repeated |
| `dataset_definitions.proto` | datasets: messages with a repeated field per component |
| `error_codes.proto` | enum `ErrorCode`, its options and the exception mappings |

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

## How Protocol Buffers describes the model, compared with `main`

|  | `main` (JSON) | This branch (Protocol Buffers) |
| --- | --- | --- |
| Source of truth | 5 JSON files in `data/` | 7 `.proto` files in `schema/` |
| Needs | `jinja2`, `dataclasses_json` | as `main`, plus `protobuf`, `grpcio-tools`; full `protoc` for `--native` |
| Base class | `base` field | message option `(pgm.base)`; the message repeats the fields of its base (checked) |
| Descriptions | `description` field | `//` comments (read from `SourceCodeInfo`) |
| C++ attribute types | `data_type` string | `double`, `int32` (= `ID`), `ThreePhase` (= `RealValue<asymmetric_t>`); `int32`/`double` with `(pgm.cpp_type)` |
| Enums (`LoadGenType`, ...) | not in the data (hand-written in `enum.hpp` and `enum.py`) | protobuf enums; values prefixed with the enum name in `UPPER_SNAKE_CASE`, `allow_alias`, `deprecated` + `(pgm.deprecation_message)` |
| Booleans (`status`, `energized`) | not marked (plain `IntS`) | `bool` |
| Symmetry templating | `is_template` field | message option `(pgm.symmetry_template)` on a `Sym<class>` and an `Asym<class>` message |
| Datasets, deprecated components | `dataset_definitions.json`, `deprecated` field | messages with `(pgm.dataset)`, built-in `[deprecated = true]` |
| Error codes, exception mappings | `error_codes.json` | enum `ErrorCode` with an `(error)` option per value; repeated file option `(exception_mapping)` |
| Checked when the schema is read | error code hierarchy (`code_gen.py`) | protoc: references between messages, enums and options; then `model.py` |
| The tool's own generators (`--native`) | none | cpp, java, kotlin, python, rust (protobuf message classes; Java: see [NATIVE_JAVA.md](NATIVE_JAVA.md)) |
