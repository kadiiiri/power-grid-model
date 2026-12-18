<!--
SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>

SPDX-License-Identifier: MPL-2.0
-->

# Code generation: quick start (`codegen/core`)

This branch restructures the code generation (frontend → model → templates, see [README.md](README.md)) and keeps
the JSON files in `code_generation/data/` as the source of truth. The branches `codegen/linkml`, `codegen/pkl`,
`codegen/protobuf` and `codegen/flatbuffers` build on it and replace the JSON by the schema language of a tool.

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
```

## Change the model

Edit the JSON in `code_generation/data/`, run `code_gen.py` and commit the regenerated files:

| File                                             | Contents                                                          |
| ------------------------------------------------ | ----------------------------------------------------------------- |
| `attribute_classes/{input,update,output}.json`   | attribute classes: attributes, types, base class, symmetry        |
| `dataset_class_maps/dataset_definitions.json`    | datasets and their components                                     |
| `error_codes/error_codes.json`                   | error codes, their hierarchy and the exception mappings           |
| `enums/enums.json`                               | enums used as attribute type, with their values                   |

An `IntS` attribute that holds 0 or 1 (e.g. `status`) has `"boolean": true`.

## What is generated, compared with `main`

"Same" means byte-for-byte identical to the files on `main`.

| Output                                                              | `main` (Jinja + JSON) | This branch                              |
| ------------------------------------------------------------------- | --------------------- | ---------------------------------------- |
| Source of truth                                                     | 5 JSON files          | 6 JSON files (added `enums.json`)        |
| C++ attribute structs (`input/update/output.hpp`)                   | yes                   | same                                     |
| C++ meta data (`meta_gen/*.hpp`) and layout static asserts          | yes                   | same                                     |
| C++ `PowerGridErrorCode` and its static asserts                     | yes                   | same                                     |
| C API `error_codes.h` and `dataset_definitions.h/.cpp`              | yes                   | same                                     |
| C++ API `throw_coded_error`                                         | yes                   | same                                     |
| Python `dataset_definitions.py` and `error_codes.py`                | yes                   | same                                     |
| Generated C++ and Python test files                                 | yes                   | same                                     |
| Java data model: a record per component of `input` (22), `update`   | no                    | new (`--targets java`); compiles         |
| (21) and `sym_output`/`asym_output`/`sc_output` (65), 5 datasets    |                       |                                          |
| Java enums with native values (`LoadGenType`, ...) and `ThreePhase` | no                    | new                                      |
| Java `ErrorCode`, exception hierarchy, name enums                   | no                    | new                                      |
| Kotlin and Rust: error codes and name enums                         | no                    | new (`--targets kotlin rust`); not compiled |
| Validation                                                          | error code hierarchy  | also base classes, duplicate attributes, |
|                                                                     |                       | dataset references, enums, symmetry      |
| Choosing outputs                                                    | file name patterns    | `--targets`, `--output-dir`, `--list`    |
