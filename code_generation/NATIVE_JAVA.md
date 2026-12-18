<!--
SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>

SPDX-License-Identifier: MPL-2.0
-->

# Pkl's own Java generator (`--native java`)

How close does `pkl-codegen-java`, with no templates of ours, get to a usable power-grid-model Java data model? The
schema is shaped for it (below); the C, C++ and Python files still come from the Jinja templates and are unchanged.

## Generate and compile

```shell
# pkl-codegen-java: the executable jar from https://github.com/apple/pkl/releases (needs Java 17+)
PKL_CODEGEN_JAVA=/path/to/pkl-codegen-java uv run code_generation/code_gen.py --native java

# the sources are in code_generation/build/native/java/java/org/lfenergy/pgm/model (with --output-dir <dir>:
# <dir>/native/java/...; the regular targets go to <dir> as well)
javac -cp /path/to/jspecify-1.0.0.jar -d /tmp/pgm-native \
    $(find code_generation/build/native/java -name '*.java')
```

`generate_native` in `frontends/pkl_frontend.py` runs

```shell
pkl-codegen-java --output-dir <dir> --generate-javadoc --rename==org.lfenergy.pgm.model. --params-annotation=none \
    AttributeClasses.pkl Input.pkl Output.pkl Update.pkl Datasets.pkl
```

- `--rename==org.lfenergy.pgm.model.` puts the classes in a package: the modules have no package of their own, so
  the empty prefix is renamed. Without it, everything is in the default package, which named packages cannot import.
- `--params-annotation=none` drops pkl-config-java's `@Named` from the constructor parameters (only needed to load
  Pkl data into the classes). What is left to compile against is jspecify's `@NonNull`; at run time nothing is needed.
- `--generate-javadoc` turns the `///` doc comments (the attribute descriptions) into Javadoc.
- The modules: the attribute types (`AttributeClasses.pkl`: enums, `ThreePhase`), the attribute classes and the dataset
  classes. Not `Annotations.pkl`, `DatasetDefinitions.pkl` and `ErrorCodes.pkl`: they describe the schema itself.

The same modules and options (`--generate-kdoc`) go to `pkl-codegen-kotlin`; its output is not compiled here.

## Schema changes for it

The IR that `export.pkl` produces is byte-for-byte the same as before, so are all generated files.

| Change | Why | Cost |
| --- | --- | --- |
| Annotations moved to `Annotations.pkl` | the generator turns annotation classes into subclasses of `pkl.Base.Annotation`, which does not exist in Java: the output did not compile | `@Annotations.CppType`, `@Annotations.CppEnum` instead of `@CppType`, ... |
| A class templated on the symmetry is two classes: `@Symmetric` `SymLoadGenInput` (`RealValue`, a `Float`) and `@Asymmetric` `AsymLoadGenInput` (`AsymRealValue`, a `ThreePhase` class) | one Pkl class cannot be both; before, `RealValue` was a `List<Double>` of length 1 or 3 | 15 duplicated classes; `export.pkl` checks that the variants have the same base, attributes and docs |
| `AsymRealValue` is a class `ThreePhase { a; b; c }` instead of `List<Float>(length == 3)` | three named doubles instead of a list | none |
| Input and update attributes but `id` are nullable (`Float?`) | nullable types become boxed Java types: null is "not specified" | none (`export.pkl` reads the member type) |
| `Datasets.pkl`: a class per dataset (`InputDataset`, `SymOutputDataset`, `AsymOutputDataset`, ...) with a `Listing` per component, `@Deprecated` where deprecated | the dataset containers; Pkl classes are declared, not computed from `dataset_definitions.pkl` | the component lists are written twice; `export.pkl` checks that `Datasets.pkl` and `dataset_definitions.pkl` agree |

## Compared with the hand-written binding and our templates

"Hand-written" is the binding in `pgm-java` (`org.lfenergy.pgm.input/output/update`), "templates" is
`code_gen.py --targets java`. "Before" is the native output before the schema changes.

| Criterion | Hand-written | Our templates | Pkl native |
| --- | --- | --- | --- |
| Compiles | yes (its own build) | yes, `javac` alone | yes, `javac` with jspecify; before: no (16 errors: `pkl.Base.Annotation`, default package) |
| Components covered | a subset: input 7 components, sym output, sym load and source updates | all: a record per component (22 input, 21 update, 65 output) | all components have a typed list in a dataset class (108), but the classes are per attribute class (30 input, 20 update, 25 output), e.g. `SymLoadGenInput` for `sym_load` and `sym_gen` |
| Inherited attributes | flattened into each record | flattened into each record | Java inheritance (`LineInput extends BranchInput extends BaseInput`); the constructor takes them all |
| ID / IntS / boolean / double | `int`, -, `boolean`, `double` or `@Nullable Double` | `int` id; `Integer`, `Byte`, `Boolean`, `Double` | input/update: `int` id; `Integer`, `Byte`, `Boolean`, `Double`; output: `int`, `byte`, `boolean`, `double` |
| Asymmetric values | none (symmetric only) | `ThreePhase` record, `Sym*`/`Asym*` records | `AttributeClasses.ThreePhase` (`a`, `b`, `c`), `Sym*`/`Asym*` classes; before: one class with `List<Double>` |
| Enums with native values | yes, `nativeValue()` | yes, `byte nativeValue()`, `fromNativeValue()`, -128 is `null` | no: Java enums of the Python names (`CONST_POWER`, `toString()` is `"const_power"`), no native value, no Javadoc; `FaultType.NAN` is a member |
| Null semantics | `@Nullable` on optional attributes | null is "not specified" (all but `id`) | as our templates, in input and update; output non-null; before: all primitives |
| Dataset containers | `Input` record with a list per supported component, checks unique ids | 5 records, a list per component, lists copied, null is empty | 5 classes in `Datasets`, a `List` per component, `@Deprecated` where deprecated; lists stored as passed; before: none |
| Naming | Java (`Line`, `fromNode`) | Java (`Line`, `fromNode`, `SymLoad`) | classes as in the schema (`Input.LineInput`, `Output.SymNodeOutput`), fields as in the C API (`from_node`, `withFrom_node`) |
| Runtime dependencies | jspecify | none | none (jspecify to compile); before: `pkl-config-java` (`@Named`), `pkl-core` (`PClass`), and a missing `pkl.Base` |
| Builders / immutability | records, lists copied | records, lists copied | final fields, `withX(...)` copies, `equals`/`hashCode`/`toString`; no builders; base classes are open |
| Error codes, C API names | not generated | `ErrorCode`, exceptions, name enums, `DATASET`/`COMPONENT` constants | none: error codes and names are data, Pkl generates types |

Verdict: with the schema shaped for it, the native output is a compiling, dependency-free set of immutable classes that
covers every component with the right Java types, three-phase values and null semantics. It falls short on what Pkl's
generator cannot be told: Java naming, enums with native values, a class per component, and anything computed (records,
copies, checks, error codes, C API names). Our templates reach all of the criteria.

## Excerpt: the line input

The schema (`Input.pkl`; `BranchInput` declares `from_node`, `to_node`, `from_status`, `to_status`):

```pkl
class LineInput extends BranchInput {
  /// positive sequence parameters
  r1: Float?
  ...
  /// rated current
  i_n: Float?
}
```

The generated Java (`Input.java`, equality, `toString` and most `with` methods left out):

```java
package org.lfenergy.pgm.model;

public final class Input extends AttributeClasses {
  ...
  public static final class LineInput extends BranchInput {
    /**
     * positive sequence parameters
     */
    public final Double r1;
    ...
    /**
     * rated current
     */
    public final Double i_n;

    public LineInput(int id, Integer from_node, Integer to_node, Boolean from_status,
        Boolean to_status, Double r1, Double x1, Double c1, Double tan1, Double r0, Double x0,
        Double c0, Double tan0, Double i_n) {
      super(id, from_node, to_node, from_status, to_status);
      ...
    }

    public LineInput withR1(Double r1) {
      return new LineInput(id, from_node, to_node, from_status, to_status, r1, x1, c1, tan1, r0, x0, c0, tan0, i_n);
    }
    ...
  }
}
```

## What a binding still has to write by hand

- The native value of every enum (9 enums: a `switch` or a table each), and -128 ("not available") as `null`.
- The conversion to and from the C API buffers: the C API names of datasets and components (`sym_load` is a
  `SymLoadGenInput`, as is `sym_gen`: the type does not tell them apart), the attribute offsets, `null` to and from the
  C "not available" values, `ThreePhase` to and from three doubles.
- Defensive copies, null-to-empty lists, the checks of the hand-written `Input` (at least one node, unique ids) and
  builders, if wanted.
- The error codes and exceptions.
- Java naming (`fromNode`, `Line`), if wanted: Pkl has no naming option (`--rename` only renames classes and packages).
  The schema could use camelCase property names with `export.pkl` converting them back, but the schema names are the
  C API names and names such as `sn_1` and `uk_12_min` do not convert uniformly, so that is not done.
