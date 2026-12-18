<!--
SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>

SPDX-License-Identifier: MPL-2.0
-->

# LinkML's own Java generator (`--native java`)

How close does LinkML's `gen-java`, with no templates of ours, get to a usable Java data model of power-grid-model?
The schema is shaped for it (below). The C, C++ and Python files still come from our Jinja templates and do not
change: the frontend produces the same SchemaModel as before.

## Generate and compile

```shell
uv sync --group code-generation-native
uv run code_generation/code_gen.py --native java   # -> code_generation/build/native/java/org/lfenergy/pgm/linkml

# gen-java's classes use Lombok (compile time only). JDK 23 and later run an annotation processor only when it is
# named, hence -processorpath.
javac -cp lombok.jar -processorpath lombok.jar -d /tmp/pgm-native-java \
    $(find code_generation/build/native/java -name '*.java')
```

`generate_native` (in `frontends/linkml_frontend.py`) calls `JavaGenerator(schema, package="org.lfenergy.pgm.linkml")`
with the default template (Lombok `@Data` classes). This gives 82 classes in one package, which compile with
`javac` 25 and Lombok 1.18.48. At run time they need nothing.

Other gen-java options, tried and not used:

- `--true-enums` gives real Java enums (`WindingType windingFrom` instead of `String windingFrom`), but gen-java's
  enum template imports `com.fasterxml.jackson.annotation.JsonCreator`. With only Lombok on the classpath it fails to
  compile (22 errors); with jackson-annotations, also needed at compile time only, it compiles. The enums carry the
  LinkML name (`CONST_POWER("const_power")`), not the C value.
- `--template-variant records` (immutable records, all attributes flattened, a builder, no Lombok) cannot compile a
  `required` attribute of a primitive type: its builder writes `private int id = null;`. Without `required`, every
  attribute is boxed.
- `org.incenp.linkml` variant: needs the LinkML-Java runtime library.

## Schema changes for gen-java

- **Asymmetric variants.** gen-java has no templates, so a class templated on the symmetry (`is_template`) is the
  symmetric form (`RealValue` becomes one `Double`). Each of the 15 templated classes gets an asymmetric variant
  (`AsymLoadGenInput`, `AsymNodeOutput`, ...) with the annotation `asymmetric_variant_of`, the same attributes and
  `ThreePhase` instead of `RealValue`. `AsymOutputDataset` is the variant of `OutputDataset`. The `asym_*` components
  of the input and update datasets range over the variants. The frontend checks that a variant repeats its template
  exactly, leaves it out of the SchemaModel, and maps a component's variant back to its template.
- **`ThreePhase`** is a class (`a`, `b`, `c`: double) with annotation `cpp_type: RealValue<asymmetric_t>`. It replaces
  the type `AsymRealValue`, which gen-java turned into one `Double`. The short circuit outputs now have three values.
- **`required: true`** on `id` and on every output attribute: gen-java then uses `int`, `double` and `boolean`, and
  keeps `Integer`, `Double` and `Boolean` (null = not specified) for the other input and update attributes.
- **Package** `org.lfenergy.pgm.linkml` (`JAVA_PACKAGE` in the frontend), written to its package directory. It is
  separate from the templates' `org.lfenergy.pgm.*`, so both can be used side by side.

## Compared with the hand-written binding and our templates

| Criterion | Hand-written (`pgm-java`) | Our templates (`--targets java`) | LinkML native (`--native java`) |
| --- | --- | --- | --- |
| Compiles | yes | yes, plain `javac` | yes, `javac` + Lombok as annotation processor |
| Components covered | a selection (e.g. 7 component types in `Input`), symmetric only | all, in all 5 datasets; a record per component (`SymLoad`, `AsymLoad`, `NodeAsymOutput`, ...) | all, in all 5 datasets, but a class per attribute class (65 + 15 asymmetric variants): `sym_load` and `sym_gen` are both `LoadGenInput` |
| Inherited attributes | flattened into each record | flattened into each record | through `extends`; Lombok's `equals`, `hashCode` and `toString` ignore them (`callSuper=false`): two lines with different ids are equal |
| ID / IntS / boolean / double | `int` / - / `boolean` / `double` (`Double` if optional) | `int` id, `Integer` / `Byte` / `Boolean` / `Double` (primitives in output) | `int` id, `Integer` / `Integer` (no `byte`: gen-java maps only XSD types) / `Boolean` / `Double` (primitives in output) |
| Asymmetric values | none | `ThreePhase` record with `toArray`/`fromArray` | `ThreePhase` class (`a`, `b`, `c`), through the asymmetric variant classes |
| Enums with native values | Java enum with `nativeValue()` | Java enum with `byte nativeValue()` and `fromNativeValue` (-128 is null) | `String` fields with the LinkML name (`"const_power"`); `--true-enums`: Java enums without the C value, and needs jackson-annotations |
| Null semantics | `@Nullable` (jspecify) on chosen fields | boxed = not specified in input and update, documented | boxed = not specified in input and update (from `required`); unset dataset lists are `null` |
| Dataset containers | `Input` record, a list per component, copies, checks unique ids | a record per dataset (`SymOutputDataset`, `AsymOutputDataset`, ...), `null` is an empty list | a class per dataset with a `List<...>` per component; `OutputDataset` is the symmetric output |
| Naming | `SymLoad`, `symLoads`, `iN` | `SymLoad`, `symLoads`, `iN`, constants with the C API names | schema names: `LoadGenInput`, `symLoad` (singular), `getIN()`; no C API names |
| Documentation | Javadoc | Javadoc per attribute | class descriptions only; attribute descriptions are dropped |
| Runtime dependencies | jspecify annotations | none | none (Lombok at compile time) |
| Builders / immutability | immutable records | immutable records, builder per dataset | mutable `@Data` classes: no-argument constructor and setters, no builder |
| Deprecated components | - | `@Deprecated` | not marked |
| Error codes | hand-written | `ErrorCode`, exception hierarchy | none (`--true-enums`: an `ErrorCode` enum without the codes) |

Verdict: with the schema shaped for it, gen-java covers the whole data model with sensible types and three-phase
values. It stays a set of mutable, serialization-style beans. It cannot carry the C values of the enums, `byte`, a class
per component, immutability or the C API names, and no schema change can supply them. So for a usable binding it is a
starting point, not a replacement for the templates.

## Excerpt: the line input

```java
package org.lfenergy.pgm.linkml;

/* metamodel_version: 1.12.0 */
import java.net.URI;
import java.time.LocalDate;
import java.time.LocalTime;
import java.time.ZonedDateTime;
import java.util.List;
import lombok.*;

@Data
@EqualsAndHashCode(callSuper=false)
public class LineInput extends BranchInput {

  private Double r1;
  private Double x1;
  private Double c1;
  private Double tan1;
  private Double r0;
  private Double x0;
  private Double c0;
  private Double tan0;
  private Double iN;


}
```

`id` (`int`), `fromNode`, `toNode` (`Integer`), `fromStatus` and `toStatus` (`Boolean`) come from `BranchInput` and
`BaseInput`. The asymmetric load is `AsymLoadGenInput extends GenericLoadGenInput` with `ThreePhase pSpecified`.

## What a binding would still have to hand-write

- The C values of the enums: a mapping from the LinkML name (or, with `--true-enums`, the enum constant) to the `IntS`
  of the C API and back, for 9 enums. The `value` annotations in the schema are not in the output.
- Conversion to the C API buffers: the C names of datasets, components and attributes (`sym_load`, `p_specified`),
  `null` to and from the C "not available" values (NaN, -128, `INT32_MIN`), `ThreePhase` to and from `double[3]`, and
  `Integer` narrowed to `int8_t` for the `IntS` attributes.
- A class per component if the API should have one (`SymLoad` and `SymGen` instead of `LoadGenInput`). In the schema
  that would take an empty subclass per component and dataset (106), and the datasets ranging over them.
- Immutability and value semantics: defensive copies, empty lists instead of `null`, and `equals`/`hashCode` that
  include the inherited attributes.
- Error codes and exceptions of the C API.
- Anything gen-java's template cannot add without a template of our own: `byte`, `@Deprecated`, Javadoc per
  attribute, unused imports removed. A `_types.map` in a template directory could map `IntS` to `Byte`, but that is
  template customisation, so it is not used here.
