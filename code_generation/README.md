<!--
SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>

SPDX-License-Identifier: MPL-2.0
-->

# Code generation

Generates the code that describes the power-grid-model data model (attribute classes, datasets, components,
attributes and error codes) for every language from one source of truth.

```text
 schema sources          frontend            IR                   model.py              targets.py + templates/
 (JSON, LinkML, ...) --> frontends/*.py --> SchemaModel -------> ResolvedModel ------> C | C++ | Python | Java | Kotlin | Rust
                                            (meta_data.py)       (validated, derived)
```

* **Frontends** (`frontends/`) read a schema language and produce a `SchemaModel`, the tool-agnostic intermediate
  representation in `meta_data.py`. A frontend may also expose the schema tool's own code generators ("native"
  generation, e.g. `protoc --java_out`), but the files this repository uses never depend on them.
* **The model** (`model.py`) validates the `SchemaModel` (error code hierarchy, base classes, references between
  datasets and classes, ...) and derives everything the templates need. It knows nothing about schema languages.
* **Targets** (`targets.py`) list, per language, which Jinja templates (`templates/`) are rendered with which part of
  the model and where the output goes.

## Usage

```shell
uv sync --group code-generation

# regenerate the C, C++ and Python files of this repository (this is what CI checks)
uv run code_generation/code_gen.py

# list the frontends and targets
uv run code_generation/code_gen.py --list

# generate Java, Kotlin and Rust into code_generation/build/<target> (ignored by git)
uv run code_generation/code_gen.py --targets java kotlin rust

# generate everything into a separate directory, e.g. to compare two frontends
uv run code_generation/code_gen.py --targets all --output-dir /tmp/generated

# also run the schema tool's own generators, if the frontend has any
uv run code_generation/code_gen.py --native java kotlin
```

## Targets

| Target   | Default | Output                                                                           |
| -------- | ------- | -------------------------------------------------------------------------------- |
| `c`      | yes     | C API: `error_codes.h`, `dataset_definitions.h/.cpp`                             |
| `cpp`    | yes     | C++ core attribute classes, meta data and static asserts; error codes; C++ tests |
| `python` | yes     | `DatasetType`/`ComponentType`/`AttributeType`, error codes, Python tests         |
| `java`   | no      | `ErrorCode`, exception hierarchy, `DatasetType`/`ComponentType`/`AttributeType`  |
| `kotlin` | no      | the same as Java, as idiomatic Kotlin                                            |
| `rust`   | no      | `ErrorCode` (`#[repr(u32)]`), `DatasetType`/`ComponentType`/`AttributeType`      |

The Java, Kotlin and Rust targets contain what a binding of the C API needs on top of the raw C functions, which can
be generated from the C headers with the usual FFI tools (e.g. `jextract` for Java/Kotlin, `bindgen` for Rust).

### Adding a target

1. Add templates below `templates/<target>/`. A template is rendered once per item of its *kind*:
   * `attribute_classes`: once per attribute dataset (`input`, `update`, `output`), with `classes` and `name`;
   * `dataset_class_maps`: once, with `all_map`, `deprecated_map` and `all_attributes`;
   * `error_codes`: once, with `error_codes`, `error_code_categories`, `api_error_codes`, `user_types`, ...
2. Register them in `targets.py`. The filters `pascal_case`, `upper_snake_case` and `string_literal(language)` are
   available to all templates.

### Adding a frontend

Write `frontends/<name>_frontend.py` with a `load() -> SchemaModel` function and a `FRONTEND` object, and register it
in `frontends/__init__.py`. Order matters: the generated code lists everything in the order of the `SchemaModel`.
A new frontend is correct if `code_gen.py --frontend <name>` leaves the repository unchanged.
