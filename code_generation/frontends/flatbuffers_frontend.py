# SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>
#
# SPDX-License-Identifier: MPL-2.0

"""Frontend for the FlatBuffers schema in schema/ (see README.md for its conventions).

flatc compiles the schema to a binary schema (.bfbs). That is itself a FlatBuffer of FlatBuffers' reflection schema
(reflection.fbs), which this module reads with the FlatBuffers Python runtime. The binary schema sorts tables, fields,
enums and enum values, so the declaration order is recovered from field ids, enum values and union members.

The schema is shaped for flatc's own code generators too (code_gen.py --native, see NATIVE_JAVA.md): a table repeats the
fields of its base class, and a class templated on the symmetry is two tables, SymX and AsymX. This module checks those
and folds them back into the model, in which a class only has its own attributes and a templated class is one class.
"""

import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import flatbuffers
from flatbuffers import number_types
from frontends import Frontend
from meta_data import (
    AllDatasetMapData,
    Attribute,
    AttributeClass,
    DatasetMapData,
    DatasetMetaData,
    EnumData,
    EnumValueData,
    ErrorCodeData,
    ErrorCodeMetaData,
    ExceptionMappingData,
    ObjectMapData,
    SchemaModel,
)

SCHEMA_DIR = Path(__file__).parents[1] / "schema"
ROOT_SCHEMA = SCHEMA_DIR / "power_grid_model.fbs"
NAMESPACE = "power_grid_model"
THREE_PHASE = f"{NAMESPACE}.ThreePhase"  # the table of a RealValue<asymmetric_t>
SYMMETRIES = ("Sym", "Asym")  # the name prefixes of the two tables of a class templated on the symmetry
FLATC_VERSION = "26.12.11"  # the version used in CI

# --------------------------------------------------------------------------------------------------------------------
# flatc


def _flatc() -> str:
    flatc = os.environ.get("FLATC") or shutil.which("flatc")
    if not flatc:
        raise RuntimeError(
            "The FlatBuffers compiler flatc was not found. Put it on the PATH or point the FLATC environment variable "
            f"at it; release binaries (version {FLATC_VERSION}) are at https://github.com/google/flatbuffers/releases"
        )
    return flatc


def _run_flatc(*args: str) -> None:
    result = subprocess.run(  # noqa: S603 # flatc as configured by the developer
        [_flatc(), "--warnings-as-errors", *args], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise RuntimeError(f"flatc {' '.join(args)} failed:\n{result.stdout}{result.stderr}")


def _compile_schema() -> bytes:
    with tempfile.TemporaryDirectory() as output_dir:
        _run_flatc("--binary", "--schema", "--bfbs-comments", "-o", output_dir, str(ROOT_SCHEMA))
        return (Path(output_dir) / ROOT_SCHEMA.with_suffix(".bfbs").name).read_bytes()


# --------------------------------------------------------------------------------------------------------------------
# reading a binary schema
#
# The slots below are the field indices of the tables in FlatBuffers' reflection.fbs. That schema only ever appends
# fields, so they are stable across FlatBuffers versions.

# reflection.BaseType
_BOOL = 2
_BYTE = 3
_INT = 7
_DOUBLE = 12
_VECTOR = 14
_OBJ = 15


class _Table:
    """A table of the binary schema, read by slot."""

    def __init__(self, buf: bytearray, pos: int):
        self._tab = flatbuffers.table.Table(buf, pos)

    def _offset(self, slot: int) -> int:
        return self._tab.Offset(4 + 2 * slot)

    def scalar(self, slot: int, flags: type, default: int) -> int:
        return self._tab.GetSlot(4 + 2 * slot, default, flags)

    def float_scalar(self, slot: int, flags: type, default: float) -> float:
        return self._tab.GetSlot(4 + 2 * slot, default, flags)

    def string(self, slot: int) -> str:
        offset = self._offset(slot)
        return self._tab.String(self._tab.Pos + offset).decode() if offset else ""

    def table(self, slot: int) -> "_Table | None":
        offset = self._offset(slot)
        return _Table(self._tab.Bytes, self._tab.Indirect(self._tab.Pos + offset)) if offset else None

    def _vector(self, slot: int) -> list[int]:
        offset = self._offset(slot)
        if not offset:
            return []
        start = self._tab.Vector(offset)
        return [start + 4 * i for i in range(self._tab.VectorLen(offset))]

    def tables(self, slot: int) -> list["_Table"]:
        return [_Table(self._tab.Bytes, self._tab.Indirect(position)) for position in self._vector(slot)]

    def strings(self, slot: int) -> list[str]:
        return [self._tab.String(position).decode() for position in self._vector(slot)]

    def attributes(self, slot: int) -> dict[str, str]:
        return {key_value.string(0): key_value.string(1) for key_value in self.tables(slot)}  # KeyValue: key, value

    def documentation(self, slot: int) -> str:
        return " ".join(line.strip() for line in self.strings(slot))


@dataclass(frozen=True)
class _Type:
    base_type: int
    element: int
    index: int  # into _Schema.objects (tables) or _Schema.enums
    base_size: int

    @classmethod
    def read(cls, table: "_Table | None") -> "_Type":
        if table is None:
            raise ValueError("Binary schema without a type")
        return cls(
            base_type=table.scalar(0, number_types.Int8Flags, 0),
            element=table.scalar(1, number_types.Int8Flags, 0),
            index=table.scalar(2, number_types.Int32Flags, -1),
            base_size=table.scalar(4, number_types.Uint32Flags, 4),
        )


@dataclass(frozen=True)
class _Field:
    name: str
    type: _Type
    id: int
    deprecated: bool
    attributes: dict[str, str]
    documentation: str
    default: tuple[int, float]  # default_integer, default_real
    optional: bool  # = null

    @classmethod
    def read(cls, table: _Table) -> "_Field":
        return cls(
            name=table.string(0),
            type=_Type.read(table.table(1)),
            id=table.scalar(2, number_types.Uint16Flags, 0),
            deprecated=bool(table.scalar(6, number_types.BoolFlags, 0)),
            attributes=table.attributes(9),
            documentation=table.documentation(10),
            default=(
                table.scalar(4, number_types.Int64Flags, 0),
                table.float_scalar(5, number_types.Float64Flags, 0.0),
            ),
            optional=bool(table.scalar(11, number_types.BoolFlags, 0)),
        )


@dataclass(frozen=True)
class _Object:
    name: str  # fully qualified, e.g. power_grid_model.input.NodeInput
    fields: list[_Field]  # in declaration order
    attributes: dict[str, str]

    @classmethod
    def read(cls, table: _Table) -> "_Object":
        fields = sorted((_Field.read(field) for field in table.tables(1)), key=lambda field: field.id)
        return cls(name=table.string(0), fields=fields, attributes=table.attributes(5))

    @property
    def short_name(self) -> str:
        return self.name.rpartition(".")[2]

    @property
    def namespace(self) -> str:
        return self.name.rpartition(".")[0]

    @property
    def symmetry(self) -> str | None:
        """Sym or Asym for a variant of a class or dataset templated on the symmetry (pgm_template), else None."""
        if "pgm_template" not in self.attributes:
            return None
        for prefix in SYMMETRIES:
            if self.short_name.startswith(prefix) and self.short_name[len(prefix) :][:1].isupper():
                return prefix
        raise ValueError(f"{self.name} has (pgm_template), but its name does not start with {' or '.join(SYMMETRIES)}")

    @property
    def template_name(self) -> str:
        """The name of the class or dataset: without the Sym or Asym prefix of a variant."""
        return self.short_name[len(self.symmetry or "") :]


@dataclass(frozen=True)
class _EnumValue:
    name: str
    value: int
    union_type: _Type  # for a union member: the table
    attributes: dict[str, str]
    documentation: str

    @classmethod
    def read(cls, table: _Table) -> "_EnumValue":
        return cls(
            name=table.string(0),
            value=table.scalar(1, number_types.Int64Flags, 0),
            union_type=_Type.read(table.table(3)),
            attributes=table.attributes(5),
            documentation=table.documentation(4),
        )


@dataclass(frozen=True)
class _Enum:
    name: str
    values: list[_EnumValue]  # sorted by value
    is_union: bool
    underlying_type: _Type
    attributes: dict[str, str]
    documentation: str

    @classmethod
    def read(cls, table: _Table) -> "_Enum":
        return cls(
            name=table.string(0),
            values=[_EnumValue.read(value) for value in table.tables(1)],
            is_union=bool(table.scalar(2, number_types.BoolFlags, 0)),
            underlying_type=_Type.read(table.table(3)),
            attributes=table.attributes(4),
            documentation=table.documentation(5),
        )

    @property
    def short_name(self) -> str:
        return self.name.rpartition(".")[2]


@dataclass(frozen=True)
class _Schema:
    objects: list[_Object]  # sorted by name; _Type.index refers to this list
    enums: list[_Enum]  # sorted by name

    @classmethod
    def read(cls, buffer: bytes) -> "_Schema":
        buf = bytearray(buffer)
        if not flatbuffers.util.BufferHasIdentifier(buf, 0, b"BFBS"):
            raise ValueError("Not a binary FlatBuffers schema")
        root = _Table(buf, flatbuffers.encode.Get(flatbuffers.packer.uoffset, buf, 0))
        return cls(
            objects=[_Object.read(table) for table in root.tables(0)],
            enums=[_Enum.read(table) for table in root.tables(1)],
        )

    def object(self, name: str) -> _Object:
        for obj in self.objects:
            if obj.name == name:
                return obj
        raise ValueError(f"The schema has no table '{name}'")

    def enum(self, name: str) -> _Enum:
        for enum in self.enums:
            if enum.name == name:
                return enum
        raise ValueError(f"The schema has no enum '{name}'")


# --------------------------------------------------------------------------------------------------------------------
# binary schema -> SchemaModel

# the C++ type of an attribute without a pgm_cpp_type attribute
_DEFAULT_CPP_TYPES = {_DOUBLE: "double", _INT: "ID", _BYTE: "IntS"}


def _description(documentation: str, what: str) -> str:
    if not documentation:
        raise ValueError(f"{what} has no /// description")
    return documentation


def _is_three_phase(field_type: _Type, schema: _Schema) -> bool:
    return field_type.base_type == _OBJ and schema.objects[field_type.index].name == THREE_PHASE


def _attribute(
    field: _Field, class_name: str, schema: _Schema, three_phase: str = "RealValue<asymmetric_t>"
) -> Attribute:
    """An attribute; three_phase is the C++ type of a ThreePhase field (RealValue<sym> in a templated class)."""
    what = f"Attribute '{class_name}.{field.name}'"
    if field.deprecated:
        raise ValueError(f"{what}: FlatBuffers' (deprecated) removes the field from the generated code; do not use it")
    cpp_type = field.attributes.get("pgm_cpp_type")
    field_type = field.type
    boolean = False
    if _is_three_phase(field_type, schema) and cpp_type is None:
        cpp_type = three_phase
    elif field_type.base_type == _BYTE and field_type.index >= 0:  # an enum: the C++ type is the enum itself
        enum = schema.enums[field_type.index]
        if cpp_type is not None or "pgm_extends" in enum.attributes:
            raise ValueError(f"{what}: use the enum without (pgm_cpp_type), and not an enum with (pgm_extends)")
        cpp_type = enum.short_name
    elif field_type.base_type == _BOOL and cpp_type is None:  # an IntS that holds 0 or 1
        cpp_type, boolean = "IntS", True
    elif field_type.base_type == _BYTE:
        cpp_type = cpp_type or _DEFAULT_CPP_TYPES[_BYTE]  # IntS, or an enum split over several FlatBuffers enums
    elif field_type.base_type in _DEFAULT_CPP_TYPES and cpp_type is None:
        cpp_type = _DEFAULT_CPP_TYPES[field_type.base_type]
    else:
        raise ValueError(
            f"{what}: unsupported type; use float64, int32, int8, bool, an enum or ThreePhase, see pgm_attributes.fbs"
        )
    return Attribute(
        data_type=cpp_type, names=field.name, description=_description(field.documentation, what), boolean=boolean
    )


def _own_fields(obj: _Object, schema: _Schema) -> list[_Field]:
    """The fields of a table without those it repeats from its base class (pgm_base), checking that they are equal."""
    if "pgm_base" not in obj.attributes:
        return obj.fields
    base = schema.object(f"{obj.namespace}.{obj.attributes['pgm_base']}")
    if base.symmetry is not None:
        raise ValueError(f"{obj.name}: a base class cannot be templated on the symmetry ({base.name})")
    if obj.fields[: len(base.fields)] != base.fields:
        raise ValueError(
            f"{obj.name} must start with the fields of its base class {base.short_name}, equal in name, type, default, "
            "attributes and description"
        )
    return obj.fields[len(base.fields) :]


def _attribute_class(obj: _Object, variants: dict[str, _Object], schema: _Schema) -> AttributeClass:
    """The attribute class of a table, or of the SymX and AsymX tables of a class X templated on the symmetry."""
    if obj.symmetry is None:
        return AttributeClass(
            name=obj.short_name,
            attributes=[_attribute(field, obj.short_name, schema) for field in _own_fields(obj, schema)],
            base=obj.attributes.get("pgm_base"),
            is_template=False,
        )
    name = obj.template_name
    if set(variants) != set(SYMMETRIES):
        tables = " and ".join(prefix + name for prefix in SYMMETRIES)
        raise ValueError(f"Class {name} is templated on the symmetry, so it needs the tables {tables}")
    sym, asym = variants["Sym"], variants["Asym"]
    if sym.attributes != asym.attributes:
        raise ValueError(f"{sym.name} and {asym.name} must have the same attributes (pgm_base, ...)")
    sym_fields, asym_fields = _own_fields(sym, schema), _own_fields(asym, schema)
    if [field.name for field in sym_fields] != [field.name for field in asym_fields]:
        raise ValueError(f"{sym.name} and {asym.name} must have the same fields")
    attributes = []
    for sym_field, asym_field in zip(sym_fields, asym_fields, strict=True):
        if sym_field == asym_field:
            attributes.append(_attribute(sym_field, name, schema))
        elif (
            sym_field.type.base_type == _DOUBLE
            and _is_three_phase(asym_field.type, schema)
            and (sym_field.attributes, sym_field.documentation) == (asym_field.attributes, asym_field.documentation)
        ):
            attributes.append(_attribute(asym_field, name, schema, three_phase="RealValue<sym>"))
        else:
            raise ValueError(
                f"Attribute '{name}.{sym_field.name}' must be equal in {sym.short_name} and {asym.short_name}, or be "
                "float64 in the one and ThreePhase in the other"
            )
    return AttributeClass(name=name, attributes=attributes, base=sym.attributes.get("pgm_base"), is_template=True)


def _attribute_datasets(schema: _Schema) -> list[DatasetMetaData]:
    """One attribute dataset per namespace power_grid_model.<dataset>; its union AttributeClass orders the classes.

    A class templated on the symmetry is generated where the first of its two tables is listed.
    """
    datasets = []
    for union in schema.enums:
        namespace, _, name = union.name.rpartition(".")
        if not union.is_union or name != "AttributeClass" or namespace.rpartition(".")[0] != NAMESPACE:
            continue
        # the members are numbered in declaration order; NONE (0) is implicit
        tables = [schema.objects[value.union_type.index] for value in union.values if value.value != 0]
        in_namespace = {obj.name for obj in schema.objects if obj.namespace == namespace}
        if missing := sorted(in_namespace - {obj.name for obj in tables}):
            raise ValueError(f"Tables {missing} are not listed in {union.name}")
        if foreign := sorted({obj.name for obj in tables} - in_namespace):
            raise ValueError(f"{union.name} lists tables of another namespace: {foreign}")
        variants: dict[str, dict[str, _Object]] = {}  # template name -> symmetry -> table
        for obj in tables:
            if obj.symmetry is not None:
                variants.setdefault(obj.template_name, {})[obj.symmetry] = obj
        classes: list[AttributeClass] = []
        for obj in tables:
            if obj.symmetry is None or obj.template_name not in {cls.name for cls in classes}:
                classes.append(_attribute_class(obj, variants.get(obj.template_name, {}), schema))
        datasets.append(DatasetMetaData(name=namespace.rpartition(".")[2], classes=classes))
    # the order of the attribute datasets does not matter for the output; sort it to be deterministic
    return sorted(datasets, key=lambda dataset: dataset.name)


def _components(dataset: _Object, schema: _Schema) -> list[ObjectMapData]:
    components = []
    for field in dataset.fields:
        if field.type.base_type != _VECTOR or field.type.element != _OBJ:
            raise ValueError(f"{dataset.name}.{field.name} must be a vector of an attribute class, e.g. [Node]")
        cls = schema.objects[field.type.index]
        # the variant of a templated class follows from the dataset variant, or else from the component name
        symmetry = dataset.symmetry or next((p for p in SYMMETRIES if field.name.startswith(f"{p.lower()}_")), None)
        if cls.symmetry is not None and cls.symmetry != symmetry:
            expected = symmetry or " or ".join(SYMMETRIES)
            raise ValueError(f"{dataset.name}.{field.name}: use the {expected} variant, not {cls.name}")
        components.append(
            ObjectMapData(
                names=[field.name], class_name=cls.template_name, deprecated="pgm_deprecated" in field.attributes
            )
        )
    return components


def _dataset_maps(schema: _Schema) -> AllDatasetMapData:
    """The fields of table DatasetDefinitions are the datasets; the fields of each dataset table its components.

    A dataset templated on the symmetry is two fields, sym_<dataset> and asym_<dataset>, with the same components. It is
    generated where the first of them is.
    """
    datasets: dict[str, DatasetMapData] = {}
    symmetries: dict[str, list[str]] = {}  # templated dataset -> the variants seen
    for dataset_field in schema.object(f"{NAMESPACE}.DatasetDefinitions").fields:
        if dataset_field.type.base_type != _OBJ:
            raise ValueError(f"DatasetDefinitions.{dataset_field.name} must be a table")
        dataset = schema.objects[dataset_field.type.index]
        name = dataset_field.name
        if dataset.symmetry is not None:
            prefix = f"{dataset.symmetry.lower()}_"
            if not name.startswith(prefix):
                raise ValueError(f"DatasetDefinitions.{name} holds {dataset.short_name}: name it {prefix}<dataset>")
            name = name.removeprefix(prefix)
            symmetries.setdefault(name, []).append(dataset.symmetry)
        data = DatasetMapData(
            name=name, is_template=dataset.symmetry is not None, components=_components(dataset, schema)
        )
        if name not in datasets:
            datasets[name] = data
        elif datasets[name] != data or not data.is_template:
            raise ValueError(f"Dataset {name} is listed twice, or its sym_ and asym_ variants differ in components")
    if incomplete := sorted(name for name, seen in symmetries.items() if sorted(seen) != sorted(SYMMETRIES)):
        raise ValueError(f"Datasets {incomplete} need exactly one sym_ and one asym_ variant")
    return AllDatasetMapData(all_datasets=list(datasets.values()))


def _enum_values(enum: _Enum) -> list[EnumValueData]:
    # the binary schema sorts the values; they are declared with the non-negative values in ascending order, followed
    # by the negative (special) values in descending order, e.g. 0, 1, 2, -1 (default), -128 (not available)
    return [
        EnumValueData(
            name=value.name,
            value=value.value,
            description=_description(value.documentation, f"Enum value '{enum.short_name}.{value.name}'"),
            deprecated=value.attributes.get("pgm_deprecated"),
        )
        for value in sorted(enum.values, key=lambda value: (value.value < 0, abs(value.value)))
    ]


def _enums(schema: _Schema) -> list[EnumData]:
    """The int8 enums (the enums of the C++ core) in the order of the fields of table Enums.

    An enum with (pgm_extends: "X") is not listed there: its members are appended to those of enum X, in the order of
    the names of the extending enums.
    """
    int8_enums = [enum for enum in schema.enums if not enum.is_union and enum.underlying_type.base_type == _BYTE]
    listed = []
    for field in schema.object(f"{NAMESPACE}.Enums").fields:
        if field.type.base_type != _BYTE or field.type.index < 0:
            raise ValueError(f"Enums.{field.name} must have an int8 enum as its type")
        listed.append(schema.enums[field.type.index])
    by_name = {enum.short_name: enum for enum in listed}
    extensions: dict[str, list[_Enum]] = {name: [] for name in by_name}
    for enum in int8_enums:
        if "pgm_extends" in enum.attributes:
            if enum.attributes["pgm_extends"] not in by_name:
                raise ValueError(f"{enum.name} extends '{enum.attributes['pgm_extends']}', which is not in table Enums")
            extensions[enum.attributes["pgm_extends"]].append(enum)
        elif enum not in listed:
            raise ValueError(f"{enum.name} is not listed in table Enums")
    if len(by_name) != len(listed) or any("pgm_extends" in enum.attributes for enum in listed):
        raise ValueError("Table Enums must list every enum once, and no enum with (pgm_extends)")
    return [
        EnumData(
            name=enum.short_name,
            description=_description(enum.documentation, f"Enum '{enum.short_name}'"),
            values=[value for part in [enum, *extensions[enum.short_name]] for value in _enum_values(part)],
        )
        for enum in listed
    ]


def _error_codes(schema: _Schema) -> ErrorCodeMetaData:
    """Error codes in hierarchy order; the index and base type of each follow from its value."""
    enum = schema.enum(f"{NAMESPACE}.ErrorCode")
    if "pgm_level_n_bits" not in enum.attributes:
        raise ValueError(f"{enum.name} needs (pgm_level_n_bits: <bits per level>)")
    level_n_bits = int(enum.attributes["pgm_level_n_bits"])
    max_bits = 8 * enum.underlying_type.base_size
    n_levels = max_bits // level_n_bits
    mask = (1 << level_n_bits) - 1

    def levels(value: int) -> tuple[int, ...]:  # the index at each level, from the top level down
        return tuple((value >> (level_n_bits * level)) & mask for level in range(n_levels))

    by_value = {value.value: value for value in enum.values}
    error_codes = []
    # depth first, every error code after its base and its siblings by index: sort by the indices from the top down
    for value in sorted(enum.values, key=lambda value: levels(value.value)):
        indices = levels(value.value)
        depth = max((level for level, index in enumerate(indices) if index), default=0)
        base_type = None
        if depth > 0:
            base_value = value.value & ~(mask << (level_n_bits * depth))
            if base_value not in by_value:
                raise ValueError(f"Error code '{value.name}' has no base error code with value 0x{base_value:08X}")
            base_type = by_value[base_value].name
        error_codes.append(
            ErrorCodeData(
                name=value.name,
                index=indices[depth],
                value=f"0x{value.value:0{max_bits // 4}X}",
                description=_description(value.documentation, f"Error code '{value.name}'"),
                base_type=base_type,
                user_type=value.attributes.get("pgm_user_type"),
                public="pgm_private" not in value.attributes,
            )
        )

    exception_mappings = []
    for value in schema.enum(f"{NAMESPACE}.CoreException").values:  # declaration order: the values are implicit
        if "pgm_error_code" not in value.attributes:
            raise ValueError(f"Exception '{value.name}' needs (pgm_error_code: \"<error code>\")")
        exception_mappings.append(
            ExceptionMappingData(exception=value.name, error_code=value.attributes["pgm_error_code"])
        )

    return ErrorCodeMetaData(
        error_code_level_n_bits=level_n_bits,
        error_code_max_bits=max_bits,
        error_codes=error_codes,
        exception_mappings=exception_mappings,
    )


def load() -> SchemaModel:
    schema = _Schema.read(_compile_schema())
    return SchemaModel(
        attribute_datasets=_attribute_datasets(schema),
        dataset_maps=_dataset_maps(schema),
        error_codes=_error_codes(schema),
        enums=_enums(schema),
        source_files=[str(file) for file in sorted(SCHEMA_DIR.glob("*.fbs"))],
    )


# --------------------------------------------------------------------------------------------------------------------
# native generation: flatc's own code generators

# flatc 26.12.11 also has Lua and Nim generators, but they write nothing for a schema with namespaces
_NATIVE_FLAGS: dict[str, tuple[str, ...]] = {
    "cpp": ("--cpp",),
    "csharp": ("--csharp",),
    "dart": ("--dart",),
    "go": ("--go",),
    # the object API adds a plain class per table (e.g. LineInputT, with nullable optional attributes), next to the
    # FlatBuffers accessors; the package prefix gives org.lfenergy.power_grid_model.* (see NATIVE_JAVA.md)
    "java": ("--java", "--gen-object-api", "--java-package-prefix", "org.lfenergy"),
    "jsonschema": ("--jsonschema",),
    "kotlin": ("--kotlin",),
    "php": ("--php",),
    "python": ("--python",),
    "rust": ("--rust",),
    "swift": ("--swift",),
    "ts": ("--ts",),
}
# flatc 26.12.11 rejects optional scalars (= null) for these; they get a copy of the schema without them, in which an
# absent attribute reads as 0 (false) instead of "not specified"
_NO_OPTIONAL_SCALARS = {"dart", "jsonschema", "php"}


def _without_optional_scalars(schema_dir: Path) -> None:
    for path in schema_dir.glob("*.fbs"):
        path.write_text(re.sub(r"^(\s+\w+: [\w.]+) = null\b", r"\1", path.read_text(), flags=re.MULTILINE))


def generate_native(languages: list[str], output_dir: Path) -> None:
    for language in languages:
        language_dir = output_dir / language
        language_dir.mkdir(parents=True, exist_ok=True)
        print(f"Generating {language} with flatc into {language_dir}")
        with tempfile.TemporaryDirectory() as schema_dir:
            root_schema = ROOT_SCHEMA
            if language in _NO_OPTIONAL_SCALARS:
                shutil.copytree(SCHEMA_DIR, schema_dir, dirs_exist_ok=True)
                _without_optional_scalars(Path(schema_dir))
                root_schema = Path(schema_dir) / ROOT_SCHEMA.name
            _run_flatc(*_NATIVE_FLAGS[language], "--gen-all", "-o", str(language_dir), str(root_schema))


FRONTEND = Frontend(
    name="flatbuffers",
    description="FlatBuffers schema in code_generation/schema (needs flatc)",
    load=load,
    native_languages=tuple(_NATIVE_FLAGS),
    generate_native=generate_native,
)
