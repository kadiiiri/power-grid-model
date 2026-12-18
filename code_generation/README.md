<!--
SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>

SPDX-License-Identifier: MPL-2.0
-->

# Code generation

Generates the code that describes the power-grid-model data model (attribute classes, datasets, components,
attributes, enums and error codes) for every language from one source of truth.

```text
 schema/*.proto  frontend            IR              model.py              targets.py + templates/
 (protobuf) ---> frontends/*.py ---> SchemaModel --> ResolvedModel ------> C | C++ | Python | Java | Kotlin | Rust
                                     (meta_data.py)  (validated, derived)
```

* **Frontends** (`frontends/`) read a schema language (currently only protobuf) and produce a `SchemaModel`, the
  tool-agnostic intermediate representation in `meta_data.py`. A frontend may also expose the schema tool's own code
  generators ("native" generation, e.g. `protoc --java_out`), but the files this repository uses never depend on them.
* **The model** (`model.py`) validates the `SchemaModel` (error code hierarchy, base classes, references between
  datasets and classes, ...) and derives everything the templates need. It knows nothing about schema languages.
* **Targets** (`targets.py`) list, per language, which Jinja templates (`templates/`) are rendered with which part of
  the model and where the output goes.

## The schema

The source of truth is the [Protocol Buffers](https://protobuf.dev) schema in `schema/`. Protobuf only describes the
data model here: nothing is serialized with it, and the field numbers it requires carry no meaning (number the fields
of a message sequentially).

| File                                          | Contents                                                       |
| --------------------------------------------- | -------------------------------------------------------------- |
| `pgm_options.proto`                           | custom options for what protobuf cannot express (see comments) |
| `enums.proto`                                 | the enums of the core that attributes use as data type         |
| `three_phase.proto`                           | `ThreePhase`, the value of an asymmetric attribute             |
| `input.proto`, `output.proto`, `update.proto` | attribute classes of one attribute dataset each                |
| `dataset_definitions.proto`                   | the datasets (messages with the option `dataset`)              |
| `error_codes.proto`                           | `enum ErrorCode`, its options and the exception mappings       |

Everything is listed in the order of the schema files, which is the order of the generated code.

* **Attribute classes** are messages; the base class is the option `(pgm.base) = "BaseInput"`. Protobuf has no
  inheritance, so a message first repeats all fields of its base (same names, types, numbers and comments, which
  `code_gen.py` checks), then lists its own attributes. A class templated on the symmetry has
  `(pgm.symmetry_template) = true` and is two messages, `Sym<class>` and `Asym<class>` (e.g. `SymLoadGenInput` and
  `AsymLoadGenInput` are `LoadGenInput`). This shape makes protoc's own generators usable (see
  [NATIVE_JAVA.md](NATIVE_JAVA.md)).
* **Attributes** are fields. A `double` field is a C++ `double`, an `int32` field is an `ID`, a `bool` field is an
  `IntS` that holds 0 or 1 (a boolean attribute, e.g. `status`), a field of an enum of `enums.proto` is that enum,
  e.g. `WindingType winding_from = 10;`, and a `ThreePhase` field is a `RealValue<asymmetric_t>`. `IntS` is an `int32`
  with `[(pgm.cpp_type) = "IntS"]`; `RealValue<sym>` is a `double` with `[(pgm.cpp_type) = "RealValue<sym>"]` in the
  `Sym` message and a `ThreePhase` in the `Asym` message. In the input and update datasets every attribute but `id` is
  `optional`: its presence means that it is specified.
  The `//` comment above a field is its description. Fields directly below each other (without an empty line) may share
  the comment of the first one, e.g. `from_node` and `to_node`.
* **Enums** are the enums of `enums.proto`, with the `//` comment above them as description. Protobuf scopes enum
  values to the package, and value names repeat across enums (`nan`, `from_side`, ...), so every value is prefixed with
  its enum in `UPPER_SNAKE_CASE`: `FAULT_TYPE_NAN = -128;` is the value `nan` of `FaultType`. The number is the value in the core (`-128` is
  "not available"), `option allow_alias = true;` allows values that share a number (`ControlSide`) and a deprecated
  value has `[deprecated = true, (pgm.deprecation_message) = "..."]`.
* **Datasets** are messages with the option `(pgm.dataset) = "input"`. Each field is a component, e.g.
  `repeated SymLoadGenInput sym_load = 9;`, its type is the attribute class (the variant of the component for a
  symmetry template); `[deprecated = true]` marks a deprecated component. A dataset templated on the symmetry is a
  `Sym` and an `Asym` message (`SymOutputDataset`, `AsymOutputDataset`).
* **Error codes** are the values of `enum ErrorCode`, with the `//` comment above them as description. The option
  `(error) = {base_type: data_error, user_type: "ConflictID"}` gives the base type and the exception type of the
  bindings, `internal: true` hides an error code from the C++ API. The value must match the hierarchy (one byte per
  level, see the comment of the enum); the index of the C API is derived from it. Exception mappings are file options
  `option (exception_mapping) = {exception: "ConflictID", error_code: conflict_id};`, in their own order.

`protoc` checks the references between messages, enum values and options. `model.py` checks the rest (base classes,
error code hierarchy, duplicate attributes, ...).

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

# also run protoc's own generators (cpp, java, kotlin, python, rust) into code_generation/build/native/<language>
PROTOC=/path/to/protoc uv run code_generation/code_gen.py --native java kotlin
```

Reading the schema only needs the Python packages `protobuf` and `grpcio-tools` (which contains a protoc that can
compile the schema). Native generation needs the full `protoc` (from the
[protobuf releases](https://github.com/protocolbuffers/protobuf/releases)) on the `PATH` or in `PROTOC`. It produces
protobuf message classes of the schema: the files of this repository do not use them. The Rust generator of protoc is
experimental and its code needs the upb-based `protobuf` crate.

## Targets

| Target   | Default | Output                                                                           |
| -------- | ------- | -------------------------------------------------------------------------------- |
| `c`      | yes     | C API: `error_codes.h`, `dataset_definitions.h/.cpp`                             |
| `cpp`    | yes     | C++ core attribute classes, meta data and static asserts; error codes; C++ tests |
| `python` | yes     | `DatasetType`/`ComponentType`/`AttributeType`, error codes, Python tests         |
| `java`   | no      | data model in `org.lfenergy.pgm` (below); `ErrorCode`, exceptions, name enums    |
| `kotlin` | no      | the same as Java, as idiomatic Kotlin                                            |
| `rust`   | no      | `ErrorCode` (`#[repr(u32)]`), `DatasetType`/`ComponentType`/`AttributeType`      |

The Java, Kotlin and Rust targets contain what a binding of the C API needs on top of the raw C functions, which can
be generated from the C headers with the usual FFI tools (e.g. `jextract` for Java/Kotlin, `bindgen` for Rust).

### The Java data model

The `java` target generates the input, update and output classes of a Java API such as
[power-grid-model-java](https://github.com/PowerGridModel/power-grid-model-java), for every component:

| Package                       | Contents                                                                              |
| ----------------------------- | ------------------------------------------------------------------------------------- |
| `org.lfenergy.pgm.input`      | a record per component of `input` (`Node`, `Line`, `SymLoad`, ...) and `InputDataset` |
| `org.lfenergy.pgm.update`     | `NodeUpdate`, `SymLoadUpdate`, ... and `UpdateDataset`                                |
| `org.lfenergy.pgm.output`     | `<Component>Output`, `<Component>AsymOutput`, `<Component>ShortCircuitOutput`, and a  |
|                               | dataset record for `sym_output`, `asym_output` and `sc_output`                        |
| `org.lfenergy.pgm`            | the enums of the attributes (`LoadGenType`, `WindingType`, ...) and `ThreePhase`      |

* Each record has the attributes of its attribute class, including the inherited ones, as camelCase fields, and
  `DATASET` and `COMPONENT` constants with the names of the C API.
* Types: `ID` is `int`, `IntS` is `byte` (or `boolean` for attributes marked `boolean`, e.g. `status`), `double` is
  `double`, `RealValue<sym>` is `double` for a symmetric component and `ThreePhase` for an asymmetric one, and the
  enums are Java enums with their native values (`-128`, not available, is `null`).
* In input and update records every attribute except `id` may be `null`: not specified, or unchanged. Output
  records use primitives.
* A dataset record holds a list per component type and has a builder.

The symmetry of a component of a templated class comes from its dataset (`sym_output`) or its name (`asym_load`).

### Adding a target

1. Add templates below `templates/<target>/`. A template is rendered once per item of its *kind*:
   * `attribute_classes`: once per attribute dataset (`input`, `update`, `output`), with `classes` and `name`;
   * `dataset_class_maps`: once, with `all_map`, `deprecated_map` and `all_attributes`;
   * `error_codes`: once, with `error_codes`, `error_code_categories`, `api_error_codes`, `user_types`, ...;
   * `enums`: once per enum, with `enum`;
   * `components`: once per component of every dataset, with `component` (attributes resolved for its symmetry);
   * `datasets`: once per dataset (`input`, `sym_output`, ...), with `dataset`;
   * `model`: once, with `enums` and `datasets`.
2. Register them in `targets.py`. The filters `pascal_case`, `camel_case`, `upper_snake_case`, `plural`,
   `string_literal(language)`, `java_identifier` and `javadoc` are available to all templates.

### Adding a frontend

Write `frontends/<name>_frontend.py` with a `load() -> SchemaModel` function and a `FRONTEND` object, and register it
in `frontends/__init__.py`. Besides the attribute classes, datasets and error codes, a schema declares the enums that
attributes use as data type (with the names of the public Python API and the values of the C++ core) and which
`IntS` attributes are booleans. Order matters: the generated code lists everything in the order of the `SchemaModel`.
A new frontend is correct if `code_gen.py --frontend <name>` leaves the repository unchanged.
The protobuf frontend (`frontends/protobuf_frontend.py`) is the default and the only one.
