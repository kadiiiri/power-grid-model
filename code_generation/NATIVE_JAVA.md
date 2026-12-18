<!--
SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>

SPDX-License-Identifier: MPL-2.0
-->

# Native Java: flatc's own Java generator

How close does `flatc --java` get to a usable Java data model, without templates of ours? The schema in `schema/` is
shaped for it, and `code_gen.py --native java` runs flatc with `--gen-object-api --java-package-prefix org.lfenergy`.
The C, C++ and Python files still come from our templates and do not change: the frontend reads the reshaped schema
into the same model.

## Generate and compile

```shell
# writes code_generation/build/native/java (or <dir>/native/java with --output-dir <dir>)
uv run code_generation/code_gen.py --native java

# compile with the FlatBuffers Java runtime of the same version as flatc (26.12.11): the generated code checks it
# (Constants.FLATBUFFERS_26_12_11). Maven: com.google.flatbuffers:flatbuffers-java, or build java/ of the FlatBuffers
# sources.
javac -cp flatbuffers-java-26.12.11.jar -d /tmp/pgm-native-java $(find code_generation/build/native/java -name '*.java')
```

This gives 184 files in `org.lfenergy.power_grid_model` (and `.input`, `.update`, `.output`). They compile with
`javac -Xlint:all` without warnings. Each table has two classes:

- `LineInput`: FlatBuffers accessors over a buffer, and static builder methods (`startLineInput`, `addR1`, ...).
- `LineInputT`: the object API, a plain mutable class with getters and setters, and `pack`/`unpack` to and from the
  buffer.

## How the schema is shaped for it

| What flatc needs | Schema | Checked by the frontend |
| --- | --- | --- |
| Inherited attributes (FlatBuffers has no inheritance) | a table with `(pgm_base: "X")` first repeats all fields of `X` | the repeated fields equal those of `X` (name, type, default, attributes, description); only the own fields go into the model |
| Symmetric and asymmetric classes | a templated class `X` is two tables `SymX` and `AsymX` with `(pgm_template)`; `RealValue<sym>` is `float64` in `SymX` and `ThreePhase` in `AsymX` | same fields in both; folded back into one templated class `X` |
| Asymmetric values | `table ThreePhase { a, b, c: float64 }` in `enums.fbs`, replacing `[float64]` | `ThreePhase` maps to `RealValue<asymmetric_t>` |
| "Not specified" | input and update attributes other than `id` are optional scalars (`= null`) | not used by the model |
| Symmetric and asymmetric output | `DatasetDefinitions` has `sym_output: SymOutputDataset` and `asym_output: AsymOutputDataset` | same components; folded back into the templated dataset `output` |
| Java package | `--java-package-prefix org.lfenergy` (the namespace stays `power_grid_model`) | |

Composition (a `base: BranchInput` field instead of repeating the fields) was rejected. It leaves the schema shorter,
but the Java becomes `line.getBase().getBase().getId()`, with an extra object per level, unlike both yardsticks.
Repeating the fields makes `input.fbs`, `update.fbs` and `output.fbs` about twice as long. The frontend check keeps the
copies in step, but a new base attribute has to be added to every derived table by hand.

`ThreePhase` is a table, not a struct. For a struct, the object API constructor fills in `new ThreePhaseT()` (zeros), so
an asymmetric value that the user leaves unset would silently become 0 instead of "not specified".

## Comparison

Hand-written: `pgm-java` (`org.lfenergy.pgm`). Templates: `code_gen.py --targets java`. Native: this page.

| Criterion | Hand-written | Our templates | FlatBuffers native |
| --- | --- | --- | --- |
| Compiles | its own build (not rebuilt here) | yes, JDK only | yes, with `flatbuffers-java` 26.12.11 on the classpath; `-Xlint:all` clean |
| Components covered | a subset: 7 input components; symmetric output of node, branch, appliance and two sensor types; 2 update types | all: a record per component of every dataset (22 input, 21 update, 65 output), 5 datasets | all, but a class per attribute class, not per component: `sym_load` and `sym_gen` share `SymLoadGenInputT`, and `line`, `link` and `transformer` output share `SymBranchOutputT`. The abstract bases (`BaseInputT`, `BranchInputT`, ...) are classes too |
| Inherited attributes | yes | yes | yes, because the schema repeats them |
| ID, IntS, boolean, double | `int`, -, `boolean`, `double` | `int` id, `Integer`, `Byte`, `Boolean`, `Double` | `int` id, `Integer`, `Byte`, `Boolean`, `Double` (input and update); `int`, `byte`, `boolean`, `double` (output) |
| Asymmetric values | none (symmetric only) | `ThreePhase` record | `ThreePhaseT` (`getA/B/C`) in the `AsymX` classes; symmetric classes have `Double` |
| Enums with native values | Java enums with `nativeValue()` | Java enums with `nativeValue()` and `fromNativeValue()`; -128 is `null` | no Java enums: `final class LoadGenType` with `byte` constants (`const_power = 0`). Attributes are typed `Byte`, so any byte is accepted. `name(int)` only for gap-free enums. `ErrorCode` is `long` constants |
| Null semantics | `@Nullable` on some attributes | `null` = not specified, for every input and update attribute except `id` | reading: the same as the templates. Writing has two flatc 26.12.11 bugs, see below |
| Dataset containers | records with a `List` per component (subset), validated | a record per dataset with a `List` per component | `InputDatasetT`, `UpdateDatasetT`, `SymOutputDatasetT`, `AsymOutputDatasetT`, `ScOutputDatasetT` with an array per component (`SymLoadGenInputT[] getSymLoad()`). The array is `null` until set and empty after reading. `DatasetDefinitionsT` holds them all and has the only `serializeToBinary` |
| Naming | `org.lfenergy.pgm`, component names (`SymLoad`), camelCase | `org.lfenergy.pgm`, component names (`AsymLoad`), camelCase | `org.lfenergy.power_grid_model`; attribute class names plus `T` (`LineInputT`); `getIN()` for `i_n`; enum constants in snake_case; singular dataset getters (`getLine()`) |
| Runtime dependencies | jspecify (annotations) | none | `flatbuffers-java` for every class: the `T` classes import it too. `--gen-nullable` and `--gen-generated` would add `javax.annotation`, so they are not used |
| Builders and immutability | immutable records, defensive copies, validation (unique ids) | immutable records | mutable classes with setters and a no-argument constructor; no `equals`, `hashCode` or `toString` (`--gen-compare` is C++ only); FlatBuffers builders for the buffer |
| Javadoc | yes | yes, per attribute | on the accessor classes (`LineInput`); none on the `T` classes |

### Writing optional attributes: flatc 26.12.11 bugs

Reading works as intended: an absent attribute unpacks to `null`. Writing a `T` object does not:

- `pack` of a table with only scalar or table fields calls the generated `createLineInput(builder, int fromNode, ...)`.
  That method takes primitive parameters, so a `null` attribute throws a `NullPointerException`. This affects every
  table, so `DatasetDefinitionsT.serializeToBinary()` fails unless every optional attribute is set. flatc only skips
  `createX` for a table with a struct field.
- An optional scalar is added with the default 0 (`builder.addByte(3, type, 0)`). A value of 0, `false` or `0.0`
  (e.g. `LoadGenType.const_power`) is therefore not written, and reads back as `null`.
  `FlatBufferBuilder.forceDefaults(true)` fixes this, but `serializeToBinary` uses a builder without it.

They do not stop a binding that uses the `T` classes as its data model. The C API reads its own attribute buffers, not
FlatBuffers. They do matter if FlatBuffers is used for transport. Then write with the builder API:
`forceDefaults(true)`, and leave out the unspecified attributes.

### Verdict

flatc's Java output covers every component, has every inherited attribute, gives asymmetric attributes three values and
gives null for "not specified" when reading. That much comes from shaping the schema.

It stays a FlatBuffers serialization API, not a data model:
- mutable getter/setter classes per attribute class, not immutable records per component;
- `byte` constants instead of enums;
- arrays instead of lists;
- no Javadoc on the classes users touch;
- a runtime dependency in every class;
- writing objects with unspecified attributes is broken.

Our templates reach every criterion that the hand-written code sets, with all components and no dependencies.

## Excerpt: the line input

`LineInputT.java` (shortened; the `com.google.flatbuffers` imports are left out):

```java
package org.lfenergy.power_grid_model.input;

public class LineInputT {
  private int id;
  private Integer fromNode;
  private Integer toNode;
  private Boolean fromStatus;
  private Boolean toStatus;
  private Double r1;
  // ... x1, c1, tan1, r0, x0, c0, tan0
  private Double iN;

  public int getId() { return id; }
  public void setId(int id) { this.id = id; }
  public Integer getFromNode() { return fromNode; }
  public void setFromNode(Integer fromNode) { this.fromNode = fromNode; }
  // ...
  public Double getIN() { return iN; }
  public void setIN(Double iN) { this.iN = iN; }

  public LineInputT() {
    this.id = 0;
    this.fromNode = null;
    // ... every other attribute null
  }
}
```

`LineInput.java` (the accessor; shortened):

```java
  /**
   * rated current
   */
  public boolean hasIN() { return 0 != __offset(30); }
  public double iN() { int o = __offset(30); return o != 0 ? bb.getDouble(o + bb_pos) : 0.0; }
  public static void addIN(FlatBufferBuilder builder, double iN) { builder.addDouble(13, iN, 0.0); }
```

## What a binding still has to write by hand

- The conversion between the `T` objects and the buffers of the C API (FFM or JNI): attribute offsets from the meta
  data, and `null` to and from the C API's "not available" values (NaN, `na_IntS`, `na_IntID`).
- Java enums over the `byte` constants, with -128 as `null`, and an exception hierarchy over the `ErrorCode` constants.
  The templates generate both.
- A class per component, if wanted (`SymLoad` and `SymGen` instead of `SymLoadGenInputT`). Also lists instead of
  arrays, immutability, `equals`/`hashCode`, Javadoc, and input validation (unique ids, required attributes).
- If FlatBuffers is the transport: the workaround for the two bugs above (the builder API with `forceDefaults(true)`).

## Effect on the other native languages

The reshaped schema also changes what the other flatc generators produce: inherited fields, `SymX`/`AsymX` and
`ThreePhase` appear in every language, and optional scalars give nullable types where the language has them. flatc
26.12.11 rejects optional scalars for `dart`, `jsonschema` and `php`. `generate_native` gives those three a copy of the
schema without `= null`, so an absent attribute reads as 0 there, as before.
