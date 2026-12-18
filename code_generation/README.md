<!--
SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>

SPDX-License-Identifier: MPL-2.0
-->

# Code generation

Generates the code that describes the power-grid-model data model (attribute classes, datasets, components,
attributes, enums and error codes) for every language from one source of truth.

```text
 schema/*.fbs            frontend            IR                   model.py              targets.py + templates/
 (FlatBuffers)  -------> frontends/*.py --> SchemaModel -------> ResolvedModel ------> C | C++ | Python | Java | Kotlin | Rust
                                            (meta_data.py)       (validated, derived)
```

* **The schema** (`schema/`) is the source of truth: a [FlatBuffers](https://flatbuffers.dev) schema, see
  [The schema](#the-schema).
* **Frontends** (`frontends/`) read a schema language and produce a `SchemaModel`, the tool-agnostic intermediate
  representation in `meta_data.py`. A frontend may also expose the schema tool's own code generators ("native"
  generation, e.g. `flatc --java`), but the files this repository uses never depend on them.
* **The model** (`model.py`) validates the `SchemaModel` (error code hierarchy, base classes, references between
  datasets and classes, ...) and derives everything the templates need. It knows nothing about schema languages.
* **Targets** (`targets.py`) list, per language, which Jinja templates (`templates/`) are rendered with which part of
  the model and where the output goes.

## Usage

The FlatBuffers frontend needs the FlatBuffers compiler `flatc` (version 26.12.11, as in CI) on the `PATH` or in the
`FLATC` environment variable. Release binaries are on
[GitHub](https://github.com/google/flatbuffers/releases/tag/v26.12.11), e.g. `Linux.flatc.binary.g++-13.zip`.

```shell
uv sync --group code-generation
export FLATC=/path/to/flatc  # if flatc is not on the PATH

# regenerate the C, C++ and Python files of this repository (this is what CI checks)
uv run code_generation/code_gen.py

# list the frontends and targets
uv run code_generation/code_gen.py --list

# generate Java, Kotlin and Rust into code_generation/build/<target> (ignored by git)
uv run code_generation/code_gen.py --targets java kotlin rust

# generate everything into a separate directory, e.g. to compare two frontends
uv run code_generation/code_gen.py --targets all --output-dir /tmp/generated

# also run flatc's own generators, into code_generation/build/native/<language>
uv run code_generation/code_gen.py --native java kotlin
```

## The schema

`schema/power_grid_model.fbs` includes all other files; `schema/pgm_attributes.fbs` declares the custom attributes
(`pgm_*`) and explains each of them. The frontend compiles the schema with `flatc --binary --schema` and reads the
binary schema (FlatBuffers' reflection format) with the `flatbuffers` Python package. flatc runs with
`--warnings-as-errors`, so the schema must stay free of warnings.

* **Attribute classes** (`input.fbs`, `update.fbs`, `output.fbs`; namespace `power_grid_model.<dataset>`): one table
  per class; `(pgm_base: "BaseInput")` names the base class. FlatBuffers has no inheritance, so a table first repeats
  all fields of its base class and then lists its own; the frontend checks that the repeated fields equal those of the
  base class and keeps only the own ones. A class `X` templated on the symmetry is two tables with `(pgm_template)`,
  `SymX` and `AsymX`, with the same fields. A field is an attribute and its `///` comment its description. The C++
  type follows from the FlatBuffers type (`float64` -> `double`, `int32` -> `ID`, `int8` -> `IntS`, `bool` -> `IntS`
  marked as a boolean, an enum of `enums.fbs` -> that enum, e.g. `type: LoadGenType;`, the table `ThreePhase` ->
  `RealValue<asymmetric_t>`, and a field that is `float64` in `SymX` and `ThreePhase` in `AsymX` ->
  `RealValue<sym>`) or from `(pgm_cpp_type: ...)`, which only `ControlSide` needs (see below). Use `bool` for an
  `IntS` that holds 0 or 1 (`status`, `energized`). The attributes of `input` and `update` other than `id` are
  optional scalars (`= null`); this, like `bool`, only affects flatc's own code (`--native`, see
  [NATIVE_JAVA.md](NATIVE_JAVA.md)). The union `AttributeClass` at the end of each file lists the classes in the order
  in which they are generated (a templated class where its first table is); every table of the namespace must be in it.
* **Enums** (`enums.fbs`, namespace `power_grid_model`): the enums of the C++ core that attributes use, as
  `enum X : int8`. A value has the name of the public (Python) API and the value of the C++ core (`-128` is "not
  available"), its `///` comment is its description and `(pgm_deprecated: "...")` its deprecation message. The table
  `Enums` lists the enums in the order in which they are generated. FlatBuffers sorts enum values, so the values are
  generated in a fixed order: the non-negative values ascending, then the negative ones descending (`0, ..., 6, -1,
  -128`). A FlatBuffers enum cannot give two members the same value; such members go into a second enum with
  `(pgm_extends: "X")`, whose members are appended to those of `X`. `ControlSide` is the only case
  (`ControlSideBranch3` holds `side_1` = 0, ...), so `control_side` is an `int8 (pgm_cpp_type: "ControlSide")`.
* **Datasets** (`dataset_definitions.fbs`): the fields of table `DatasetDefinitions` are the datasets, the fields of a
  dataset table (e.g. `node: [input.NodeInput];`) its components; a component of a templated class names the `SymX`
  or `AsymX` table that its name (`sym_load`) or dataset variant says. A dataset with a `sym_` and an `asym_` variant is
  two fields, `sym_output: SymOutputDataset;` and `asym_output: AsymOutputDataset;`, of tables with `(pgm_template)` and
  the same components; `(pgm_deprecated)` marks a deprecated component. Do not use FlatBuffers' own
  `deprecated`: it removes the field from the generated code.
* **Error codes** (`error_codes.fbs`): `enum ErrorCode : uint32`. Each byte of a value is the index in one level of the
  hierarchy, so the base error code, the index and the order of the generated code all follow from the value; the
  indentation in the file only shows the hierarchy. `(pgm_user_type: ...)` is the exception type of the bindings and
  `(pgm_private)` hides an error code from the C++ API. `enum CoreException` maps the exceptions of the C++ core to
  error codes, in the order in which they are generated.

FlatBuffers itself sorts tables, fields, enums and enum values in its binary schema. The frontend therefore takes the
order of fields from their ids (declaration order), of attribute classes from the union members, of enums from the
fields of table `Enums`, and of exceptions from the (implicit) enum values. To add a component, an attribute, an enum or
an error code, edit the `.fbs` files and run `code_gen.py`.

### Native generation

`--native` runs flatc's own generators (`cpp`, `csharp`, `dart`, `go`, `java`, `jsonschema`, `kotlin`, `php`,
`python`, `rust`, `swift`, `ts`). They produce FlatBuffers readers and builders for the tables and plain enums for
`ErrorCode` and the enums of the attributes; they know nothing of the `pgm_*` attributes, which is why the schema
repeats inherited fields and splits templated classes. Java also gets flatc's object API (a plain class per table) and
the package `org.lfenergy.power_grid_model`; [NATIVE_JAVA.md](NATIVE_JAVA.md) compares it with the Java of our
templates. flatc rejects optional scalars for `dart`, `jsonschema` and `php`; those get a copy of the schema without
them. power-grid-model does not use the native output.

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
