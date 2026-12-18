<!--
SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>

SPDX-License-Identifier: MPL-2.0
-->

# Code generation

Generates the code that describes the power-grid-model data model (attribute classes, datasets, components,
attributes, enums and error codes) for every language from one source of truth.

```text
 schema/*.yaml    frontends/          IR               model.py               targets.py + templates/
 (LinkML) -----> linkml_frontend --> SchemaModel ---> ResolvedModel -------> C | C++ | Python | Java | Kotlin | Rust
                                     (meta_data.py)   (validated, derived)
```

The source of truth is the [LinkML](https://linkml.io) schema in `schema/` (see [The schema](#the-schema)).

* **Frontends** (`frontends/`) read a schema language and produce a `SchemaModel`, the tool-agnostic intermediate
  representation in `meta_data.py`. A frontend may also expose the schema tool's own code generators ("native"
  generation, e.g. `protoc --java_out`), but the files this repository uses never depend on them.
* **The model** (`model.py`) validates the `SchemaModel` (error code hierarchy, base classes, references between
  datasets and classes, ...) and derives everything the templates need. It knows nothing about schema languages.
* **Targets** (`targets.py`) list, per language, which Jinja templates (`templates/`) are rendered with which part of
  the model and where the output goes.

## The schema

| File                                       | Contents                                                                         |
| ------------------------------------------ | -------------------------------------------------------------------------------- |
| `power_grid_model.yaml`                    | entry point: imports the other files and documents the conventions below         |
| `types.yaml`                               | the attribute types, each with its C++ spelling (annotation `cpp_type`)          |
| `enums.yaml`                               | the enums of the attributes (`LoadGenType`, `WindingType`, ...) and their values |
| `input.yaml`, `output.yaml`, `update.yaml` | the attribute classes of each attribute dataset                                  |
| `datasets.yaml`                            | the datasets (`input`, `output`, `update`, `sc_output`) and their components     |
| `error_codes.yaml`                         | the error codes (enum `ErrorCode`) and exception mappings (enum `CoreException`) |

How to edit it:

* **Order matters everywhere**: the generated code lists classes, attributes, datasets, components, enums and their
  values, error codes and exceptions in the order in which they are declared.
* **Attribute class**: a class with `is_a` for its base class, `in_subset: [input]` (or `output`, `update`) for its
  attribute dataset, and its own attributes inline, each with a `range` (a type from `types.yaml`, an enum from
  `enums.yaml`, or `double`) and a `description`. Add `annotations: {is_template: true}` if the class is templated on
  the symmetry.
* **Boolean attribute**: an `IntS` that holds 0 or 1 (e.g. `status`) has the range `IntSBoolean`, a type based on
  LinkML's `boolean` whose C++ type is `IntS`. Languages with a boolean type generate it as a boolean.
* **New attribute type**: add it to `types.yaml` with `typeof`, `base`, `uri` and the C++ spelling as `cpp_type`.
* **Enum**: an enum of the C++ core (`enum class ... : IntS`) is a LinkML enum in `enums.yaml` with the annotation
  `underlying_type: IntS`. LinkML enums have no numeric values, so each permissible value has its C++ value as the
  annotation `value` (`-128` is "not available"; several values may share one, as in `ControlSide`), a
  `description` and, if needed, `deprecated: <message>`. The name of the enum is its C++ name.
* **Component**: an attribute of a dataset class (e.g. `InputDataset`) named after the component, with the attribute
  class as `range` and `multivalued: true`; mark it `deprecated: <reason>` to put it in the deprecated map.
* **Error code**: a permissible value of `ErrorCode` with `is_a` for its base type, a `description` and the
  annotations `value` (hexadecimal literal; the index is derived from it), `user_type` and, if needed,
  `public: false`. `model.py` checks that the value fits the hierarchy.
* **Exception mapping**: a permissible value of `CoreException`, named after the C++ exception, with the annotation
  `error_code`.

Check the result with `uv run code_generation/code_gen.py` and `git diff`; LinkML's own tools also work on the
schema, e.g. `linkml-lint code_generation/schema/power_grid_model.yaml` (from the `linkml` package).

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

# also run LinkML's own generators, into code_generation/build/native/<language>
uv run code_generation/code_gen.py --native python doc
```

Generating the code needs `linkml-runtime` (to read the schema, in the `code-generation` group); `--native` needs
the full `linkml` package (`uv sync --group code-generation-native`).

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

## Native generation

`--native <language>` runs LinkML's own generators on the schema. Their output is a by-product for exploring the data
model from other languages; nothing in this repository uses it, and it is not a substitute for the targets above:
LinkML knows nothing of the C++ memory layout, so all attributes are optional scalars, `RealValue` is a single
number, the int8/int32 ranges become plain integers, and the values of enums (annotation `value`, e.g. of the error
codes and `LoadGenType`) are not carried over: the enums are string enums.

| Language      | LinkML generator  | Output                                                                            |
| ------------- | ----------------- | --------------------------------------------------------------------------------- |
| `python`      | `gen-pydantic`    | pydantic models of the classes and datasets, enums for error codes and exceptions |
| `java`        | `gen-java`        | one class per attribute class/dataset (uses Lombok)                               |
| `rust`        | `gen-rust`        | structs and enums (optional serde/pyo3 support)                                   |
| `typescript`  | `gen-typescript`  | interfaces and enums                                                              |
| `go`          | `gen-golang`      | structs (embedded base structs)                                                   |
| `cpp`         | `gen-cpp-header`  | structs with `std::optional` members (note: `double` becomes `float`), enums      |
| `protobuf`    | `gen-proto`       | messages (base attributes flattened in) and enums                                 |
| `json-schema` | `gen-json-schema` | JSON Schema of the classes and datasets (not of the PGM JSON data format)         |
| `doc`         | `gen-doc`         | Markdown documentation, one page per class, attribute, type and enum              |
