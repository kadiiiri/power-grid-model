<!--
SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>

SPDX-License-Identifier: MPL-2.0
-->

# Code generation

Generates the code that describes the power-grid-model data model (attribute classes, datasets, components,
attributes, enums and error codes) for every language from one source of truth.

```text
 schema                frontend            IR                   model.py              targets.py + templates/
 (schema/*.pkl) ------> frontends/*.py --> SchemaModel -------> ResolvedModel ------> C | C++ | Python | Java | Kotlin | Rust
                                            (meta_data.py)       (validated, derived)
```

* **The schema** (`schema/`) is the single source of truth, written in [Pkl](https://pkl-lang.org); see
  [The schema](#the-schema).
* **Frontends** (`frontends/`) read a schema language and produce a `SchemaModel`, the tool-agnostic intermediate
  representation in `meta_data.py`. A frontend may also expose the schema tool's own code generators ("native"
  generation, e.g. `protoc --java_out`), but the files this repository uses never depend on them.
* **The model** (`model.py`) validates the `SchemaModel` (error code hierarchy, base classes, references between
  datasets and classes, ...) and derives everything the templates need. It knows nothing about schema languages.
* **Targets** (`targets.py`) list, per language, which Jinja templates (`templates/`) are rendered with which part of
  the model and where the output goes.

## The schema

The schema is a set of [Pkl](https://pkl-lang.org) modules in `schema/`:

| Module                                  | Contents                                                              |
| --------------------------------------- | --------------------------------------------------------------------- |
| `Input.pkl`, `Output.pkl`, `Update.pkl` | the attribute classes, one Pkl class each                             |
| `AttributeClasses.pkl`                  | their base module: attribute types (with C++ spelling), the enums     |
| `Annotations.pkl`                       | the annotations: C++ types and enum values, symmetry variants         |
| `dataset_definitions.pkl`               | datasets and their components, typed by `DatasetDefinitions.pkl`      |
| `Datasets.pkl`                          | the datasets as classes, a list per component (for `--native`)        |
| `error_codes.pkl`                       | error codes and C++ exception mappings, typed by `ErrorCodes.pkl`     |
| `export.pkl`                            | renders all of the above as JSON in the shape of the `SchemaModel`    |

Editing it:

* **Attribute class**: a class in `Input.pkl`, `Output.pkl` or `Update.pkl`, after its base class (`extends`). Every
  property is an attribute, in declaration order, with its description as `///` doc comment and as type `Float`
  (C++ `double`), `Boolean` (C++ `IntS` holding 0 or 1, e.g. `status`; generated as a boolean where a language has
  one) or a type alias of `AttributeClasses.pkl` (e.g. `ID`, `IntS`, `RealValue`, an enum such as `LoadGenType`). In
  `Input.pkl` and `Update.pkl` every attribute but `id` is nullable (`Float?`, null is "not specified"). A class
  templated on the symmetry is declared twice, one after the other: `@Annotations.Symmetric { template = "X" }`
  `class SymX` with `RealValue` attributes and `@Annotations.Asymmetric { template = "X" }` `class AsymX`, otherwise
  the same, with `AsymRealValue`; `export.pkl` checks that they agree. A class that is extended must be `open`.
* **Enum**: a type alias in `AttributeClasses.pkl`, annotated with `@Annotations.CppEnum`. The alias is the union of the value
  names (as in the public Python API), so an attribute only accepts those; the annotation gives each name its `int8`
  value in the C++ core (`Annotations.naIntS`, -128, is "not available"), a description and optionally a deprecation message.
  The names must be the same, in the same order, in both. The doc comment of the alias describes the enum, and the
  alias name is the C++ type name.

  ```pkl
  /// Branch sides.
  @Annotations.CppEnum {
    values {
      ["from_side"] { value = 0; description = "The from side." }
      ["to_side"] { value = 1; description = "The to side." }
    }
  }
  typealias BranchSide = "from_side" | "to_side"
  ```

* **Component**: an entry in `dataset_definitions.pkl`; `attributeClass` refers to the Pkl class itself
  (e.g. `Input.LineInput`; `Input.SymLoadGenInput` for a templated class), so a misspelled class fails to evaluate.
  Add it to the dataset class in `Datasets.pkl` too: `export.pkl` checks that the two agree.
* **Error code**: an entry in `errorCodes` of `error_codes.pkl`, with `base = errorCodes["..."]` below the top level.
  The type of `value` checks the hierarchy: the value of the base in the lower bytes and the index (at least 1) in
  the next byte. `index` is derived. An exception maps onto an error code in `exceptions`.

Order matters everywhere: the generated code lists everything in declaration order.
`pkl eval code_generation/schema/export.pkl` shows the result, `pkl format -w code_generation/schema` formats the
modules (CI checks both the formatting and the generated code).

### Getting pkl

The code generation needs the `pkl` CLI (a single native binary, no JVM), version 0.33 or later: download it from the
[releases](https://github.com/apple/pkl/releases) (e.g. `pkl-linux-amd64`, `pkl-macos-aarch64`,
`pkl-windows-amd64.exe`) or see the
[installation guide](https://pkl-lang.org/main/current/pkl-cli/index.html#installation) (e.g. `brew install pkl`).
Put it on the `PATH`, or set the `PKL` environment variable to its location.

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

### Native generation

`--native java kotlin` runs Pkl's own code generators on the schema modules, into `code_generation/build/native` (or
`<output-dir>/native`). They are the executable jars `pkl-codegen-java` and `pkl-codegen-kotlin` from the
[releases](https://github.com/apple/pkl/releases) (they need Java 17+); put them on the `PATH` or set `PKL_CODEGEN_JAVA`
/ `PKL_CODEGEN_KOTLIN`. They produce immutable classes in `org.lfenergy.pgm.model` (e.g. `Input.LineInput` with its
attributes as fields, `Datasets.InputDataset` with a list per component), the enums (e.g.
`AttributeClasses.LoadGenType`) and `AttributeClasses.ThreePhase`; the Java needs only the jspecify annotations to
compile. See [NATIVE_JAVA.md](NATIVE_JAVA.md) for how close that gets to a Java data model. They are an experiment:
nothing in this repository uses them. Pkl also has
code generators for Go and Swift (`pkl-gen-go`, `pkl-gen-swift`), which are separate tools and not wired in here.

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
