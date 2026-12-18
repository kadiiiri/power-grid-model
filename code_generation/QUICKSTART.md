<!--
SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>

SPDX-License-Identifier: MPL-2.0
-->

# Code generation: quick start (`codegen/flatbuffers`)

The source of truth is a [FlatBuffers](https://flatbuffers.dev) schema: `.fbs` files in `code_generation/schema/`, compiled by `flatc` into a binary schema that the frontend reads. It builds on `codegen/core` (frontend → model → templates, see [README.md](README.md)) and generates
the same files: the C, C++ and Python files of the repository stay byte-for-byte identical to `main`.

## Run it

```shell
uv sync --group code-generation

# flatc 26.12.11: put it on the PATH or set FLATC
curl -L -o /tmp/flatc.zip "https://github.com/google/flatbuffers/releases/download/v26.12.11/Linux.flatc.binary.g%2B%2B-13.zip"
unzip -o /tmp/flatc.zip -d ~/.local/bin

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

# flatc's own generators (cpp, csharp, dart, go, java, jsonschema, kotlin, php, python, rust, swift, ts);
# they write to code_generation/build/native/<language>; for Java see NATIVE_JAVA.md
uv run code_generation/code_gen.py --native java kotlin rust
```

## Change the model

Edit the schema, run `code_gen.py` and commit the regenerated files. flatc reports errors in the schema when `code_gen.py` compiles it (`--warnings-as-errors`).

| File in `code_generation/schema/` | Contents |
| --- | --- |
| `power_grid_model.fbs` | entry point: includes the others |
| `pgm_attributes.fbs` | the custom attributes (`pgm_base`, `pgm_template`, `pgm_cpp_type`, ...) |
| `enums.fbs` | enums used as attribute type (`enum ... : int8`) and their order (table `Enums`) |
| `input.fbs`, `update.fbs`, `output.fbs` | attribute classes, one table each, and their order (a union) |
| `dataset_definitions.fbs` | datasets: tables with a vector field per component |
| `error_codes.fbs` | enum `ErrorCode : uint32` and the exception mappings (enum `CoreException`) |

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

## How FlatBuffers describes the model, compared with `main`

|  | `main` (JSON) | This branch (FlatBuffers) |
| --- | --- | --- |
| Source of truth | 5 JSON files in `data/` | 8 `.fbs` files in `schema/` |
| Needs | `jinja2`, `dataclasses_json` | as `main`, plus the `flatc` binary (26.12.11) and the Python package `flatbuffers` |
| Base class | `base` field | table attribute `(pgm_base)`; the table repeats the fields of its base (checked) |
| Descriptions | `description` field | `///` doc comments |
| C++ attribute types | `data_type` string | `float64`, `int32` (= `ID`), `int8` (= `IntS`); table `ThreePhase` (= `RealValue<asymmetric_t>`) |
| Enums (`LoadGenType`, ...) | not in the data (hand-written in `enum.hpp` and `enum.py`) | FlatBuffers enums (`int8`); `ControlSide` split in two, as flatc rejects duplicate values |
| Booleans (`status`, `energized`) | not marked (plain `IntS`) | `bool` |
| Symmetry templating | `is_template` field | tables `SymX` and `AsymX` with `(pgm_template)`; datasets `sym_output`, `asym_output` |
| Datasets, deprecated components | `dataset_definitions.json`, `deprecated` field | tables with a vector field per component, `(pgm_deprecated)` |
| Error codes, exception mappings | `error_codes.json` | enum `ErrorCode : uint32` (base type derived from the value), enum `CoreException` |
| Checked when the schema is read | error code hierarchy (`code_gen.py`) | flatc: types; base classes and error code references are strings, checked by `model.py` |
| The tool's own generators (`--native`) | none | cpp, csharp, dart, go, java, jsonschema, kotlin, php, python, rust, swift, ts (FlatBuffers readers and builders; Java also plain classes, see [NATIVE_JAVA.md](NATIVE_JAVA.md)) |
