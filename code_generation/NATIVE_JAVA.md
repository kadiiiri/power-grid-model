<!--
SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>

SPDX-License-Identifier: MPL-2.0
-->

# Native Java: protoc's own generator as the Java data model

How close does `protoc --java_out` get to a usable power-grid-model Java data model, with only the schema shaped
for it: no protoc plugins and no templates of ours? This page compares it with a hand-written binding (`pgm-java`)
and with the Java that our Jinja templates generate (`--targets java`).

## Generate and compile

```shell
# protoc's own generators need the full protoc (https://github.com/protocolbuffers/protobuf/releases);
# the Java is written to code_generation/build/native/java (or <output dir>/native/java with --output-dir)
PROTOC=/path/to/protoc uv run code_generation/code_gen.py --native java

# compile it with only protobuf-java on the class path; its version must be at least that of protoc (4.37.0 for protoc 37)
javac -cp protobuf-java-4.37.0.jar -d /tmp/pgm-native $(find code_generation/build/native/java -name '*.java')
```

`generate_native` needs no options: everything is in the schema.

## How the schema is shaped for it

The model that `code_gen.py` reads from the schema did not change: the C, C++ and Python files are byte-for-byte the
same. The frontend checks the shape below and reads the same attribute classes from it.

| Schema | Java that protoc generates |
| --- | --- |
| `option java_package`, `java_multiple_files`, `java_outer_classname` in every file | a file per class, in `org.lfenergy.pgm` (enums, `ThreePhase`, datasets) and `org.lfenergy.pgm.input`/`.update`/`.output` |
| a message repeats the fields of its base (`(pgm.base)`), then lists its own; the frontend checks that names, types, numbers, options and comments match the base | `LineInput` has `getId()`, `getFromNode()`, ..., `getR1()`, ... |
| `optional` on every input and update attribute but `id` (checked) | `hasR1()`, `clearR1()`: presence is "specified" |
| a symmetry template is `Sym<class>` (`double` + `(pgm.cpp_type) = "RealValue<sym>"`) and `Asym<class>` (`ThreePhase`) | `SymLoadGenInput.getPSpecified()` is a `double`, `AsymLoadGenInput.getPSpecified()` a `ThreePhase` |
| `message ThreePhase { double a; double b; double c; }` (`three_phase.proto`) for `RealValue<asymmetric_t>` too | `ThreePhase.getA()`, ... |
| datasets refer to the variants; `SymOutputDataset`, `AsymOutputDataset` | `InputDataset.getSymLoadList()` is a `List<SymLoadGenInput>` |
| enum values in `UPPER_SNAKE_CASE`, prefixed with the enum (`LOAD_GEN_TYPE_CONST_POWER`) | Java constant names; `getNumber()` is the value in the C API |

Inheritance by composition (`BranchInput base = 1;` in `LineInput`) was the alternative. It keeps the schema shorter,
but the Java reads `line.getBase().getBase().getId()`, builders nest the same way, and nothing tells which nested
message is a base. Repeating the fields makes the schema longer (about 1450 to 2500 lines), but the duplication is
checked, so it cannot drift, and every class is flat as in both yardsticks.

## Comparison

Hand-written: `pgm-java` (`org.lfenergy.pgm.input.Line`, ...). Templates: `code_gen.py --targets java`. Native:
`code_gen.py --native java` with the shaped schema.

| Criterion | Hand-written | Our templates | Protobuf native |
| --- | --- | --- | --- |
| Compiles | in its own build (needs jspecify) | yes, `javac` alone (JDK 17+) | yes, `javac` with protobuf-java |
| Components covered | a subset (input: 7 of 22 components) | all: a record per component (22 input, 21 update, 65 output) and 5 datasets | all, through the attribute classes: 75 messages (30 input, 20 update, 25 output, bases included) and 5 datasets; components share a class (`sym_load` and `sym_gen` are `SymLoadGenInput`, `line` and `link` output `SymBranchOutput`) |
| Inherited attributes | yes, flattened | yes, flattened | yes, flattened (repeated in the schema, checked); no common Java supertype (`getId()` is not on an interface) |
| ID / IntS / boolean / double | `int` / - / `boolean` / `double` | input, update: `int` (id) or `Integer` / `Byte` / `Boolean` / `Double`; output: primitives | `int` / `int` (protobuf has no 8-bit integer) / `boolean` / `double` |
| Asymmetric values | not covered | `ThreePhase` record | `ThreePhase` message in the `Asym*` classes and short circuit output |
| Enums with native values | `nativeValue()` (`int`), names like `CONSTANT_POWER` | `nativeValue()` (`byte`), `fromNativeValue`, -128 is `null`; names like `CONST_POWER` | `getNumber()`/`forNumber()` (`int`); names like `LOAD_GEN_TYPE_CONST_POWER`; an extra `UNRECOGNIZED`; -128 is a constant (`FAULT_TYPE_NAN`); aliases (`ControlSide`) are static fields |
| Null semantics (input, update) | `@Nullable Double` where chosen | `null` = not specified, for every attribute but `id` | no `null`: an unset getter returns 0, `false` or the 0 enum value; `hasX()` tells whether it is specified |
| Dataset containers | `Input` record with a `List` per component, validated (nodes, unique IDs) | a record per dataset with a `List` per component | a message per dataset: `getLineList()`, `getLineCount()`, `Builder.addLine()`; in `org.lfenergy.pgm`, not in the dataset's package |
| Naming | per component (`Line`, `SymLoad`), `iN`, `pSpecified` | per component (`Line`, `SymLoadOutput`), `iN`, `pSpecified` | per C++ attribute class (`LineInput`, `SymLoadGenInput`), getters `getIN()`, `getPSpecified()`; plus `*OrBuilder` interfaces and `*Proto` descriptor classes |
| Runtime dependencies | jspecify (annotations) | none | protobuf-java (1.8 MB), at least the version of protoc |
| Builders / immutability | records (immutable, lists copied) | records (immutable, lists copied) | immutable messages with builders, `toBuilder()`, `equals`/`hashCode`, binary (de)serialization |
| Generated size | hand-written | 128 files, 6.8k lines | 184 files, 146k lines |

**Verdict.** With the shaped schema, protoc's output is a complete, compiling, typed data model: every class is
flat, booleans and doubles are typed, asymmetric values are a `ThreePhase`, presence means "specified" and the
enums carry their C values. What it cannot give is the shape of a Java API for people: a class per component,
`null` for "not specified", `byte` for `IntS`, enum names without prefix, and no runtime dependency. Those need either
our templates or a hand-written layer on top.

## Excerpt: `org.lfenergy.pgm.input.LineInput` (signatures only)

```java
public final class LineInput extends com.google.protobuf.GeneratedMessage implements LineInputOrBuilder {
  /** ID of the object */
  public int getId();
  /** node IDs to which this branch is connected at both sides */
  public boolean hasFromNode();
  public int getFromNode();
  public boolean hasToNode();
  public int getToNode();
  /** whether the branch is connected at each side */
  public boolean hasFromStatus();
  public boolean getFromStatus();
  // ... toStatus, r1, x1, c1, tan1, r0, x0, c0, tan0
  /** rated current */
  public boolean hasIN();
  public double getIN();

  public static Builder newBuilder();
  public Builder toBuilder();
  public static LineInput parseFrom(byte[] data);
  // Builder: setId(int), setFromNode(int), ..., setR1(double), clearR1(), ..., build()
}
```

```java
LineInput line = LineInput.newBuilder().setId(3).setFromNode(1).setToNode(2).setR1(0.25).build();
line.hasR1();  // true
line.hasX1();  // false: not specified (getX1() returns 0.0)
InputDataset input = InputDataset.newBuilder().addLine(line).build();
FaultType.FAULT_TYPE_NAN.getNumber();  // -128
```

## What a binding still has to hand-write

* The bridge to the C API: write the messages into the attribute buffers of PGM (via FFM or JNI) and read the output
  back. protoc knows nothing of the C layout (offsets, sizes); a binding gets it from the C API's meta data. Every
  unset attribute (`hasX()` false) becomes the "not available" value of its type (`NaN`, the minimum `ID`, `-128`).
* The conversion of `IntS` attributes (`tap_pos`, `clock`, ...) from `int` to `byte`, with a range check, and of
  enums to and from their C values (`getNumber()`, `forNumber()`, rejecting `UNRECOGNIZED`).
* A component layer if a class per component is wanted: protoc only knows the attribute classes; the component names
  are the field names of the dataset messages (readable through `InputDataset.getDescriptor()`).
* Anything that reads like Java beyond the data: `null`-returning accessors, validation of a dataset (unique IDs,
  references), the exception hierarchy of the error codes (protoc generates only the `ErrorCode` enum), and the API
  of the calculations (model, batch updates, calculation options).
