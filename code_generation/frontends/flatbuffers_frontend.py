# SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>
#
# SPDX-License-Identifier: MPL-2.0

"""Frontend for the FlatBuffers schema in schema/ (see README.md for its conventions).

flatc compiles the schema to a binary schema (.bfbs). That is itself a FlatBuffer of FlatBuffers' reflection schema
(reflection.fbs), which this module reads with the FlatBuffers Python runtime. The binary schema sorts tables, fields,
enums and enum values, so the declaration order is recovered from field ids, enum values and union members.
"""

import os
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

    @classmethod
    def read(cls, table: _Table) -> "_Field":
        return cls(
            name=table.string(0),
            type=_Type.read(table.table(1)),
            id=table.scalar(2, number_types.Uint16Flags, 0),
            deprecated=bool(table.scalar(6, number_types.BoolFlags, 0)),
            attributes=table.attributes(9),
            documentation=table.documentation(10),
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


def _attribute(field: _Field, class_name: str, schema: _Schema) -> Attribute:
    what = f"Attribute '{class_name}.{field.name}'"
    if field.deprecated:
        raise ValueError(f"{what}: FlatBuffers' (deprecated) removes the field from the generated code; do not use it")
    cpp_type = field.attributes.get("pgm_cpp_type")
    field_type = field.type
    boolean = False
    if field_type.base_type == _VECTOR and field_type.element == _DOUBLE:
        if cpp_type is None or not cpp_type.startswith("RealValue<"):
            raise ValueError(f'{what}: [float64] needs (pgm_cpp_type: "RealValue<...>")')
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
            f"{what}: unsupported type; use float64, int32, int8, bool, an enum or [float64], see pgm_attributes.fbs"
        )
    return Attribute(
        data_type=cpp_type, names=field.name, description=_description(field.documentation, what), boolean=boolean
    )


def _attribute_datasets(schema: _Schema) -> list[DatasetMetaData]:
    """One attribute dataset per namespace power_grid_model.<dataset>; its union AttributeClass orders the classes."""
    datasets = []
    for union in schema.enums:
        namespace, _, name = union.name.rpartition(".")
        if not union.is_union or name != "AttributeClass" or namespace.rpartition(".")[0] != NAMESPACE:
            continue
        # the members are numbered in declaration order; NONE (0) is implicit
        classes = [schema.objects[value.union_type.index] for value in union.values if value.value != 0]
        tables = {obj.name for obj in schema.objects if obj.namespace == namespace}
        if missing := sorted(tables - {obj.name for obj in classes}):
            raise ValueError(f"Tables {missing} are not listed in {union.name}")
        if foreign := sorted({obj.name for obj in classes} - tables):
            raise ValueError(f"{union.name} lists tables of another namespace: {foreign}")
        datasets.append(
            DatasetMetaData(
                name=namespace.rpartition(".")[2],
                classes=[
                    AttributeClass(
                        name=obj.short_name,
                        attributes=[_attribute(field, obj.short_name, schema) for field in obj.fields],
                        base=obj.attributes.get("pgm_base"),
                        is_template="pgm_template" in obj.attributes,
                    )
                    for obj in classes
                ],
            )
        )
    # the order of the attribute datasets does not matter for the output; sort it to be deterministic
    return sorted(datasets, key=lambda dataset: dataset.name)


def _dataset_maps(schema: _Schema) -> AllDatasetMapData:
    """The fields of table DatasetDefinitions are the datasets; the fields of each dataset table its components."""
    datasets = []
    for dataset_field in schema.object(f"{NAMESPACE}.DatasetDefinitions").fields:
        if dataset_field.type.base_type != _OBJ:
            raise ValueError(f"DatasetDefinitions.{dataset_field.name} must be a table")
        dataset = schema.objects[dataset_field.type.index]
        components = []
        for field in dataset.fields:
            if field.type.base_type != _VECTOR or field.type.element != _OBJ:
                raise ValueError(f"{dataset.name}.{field.name} must be a vector of an attribute class, e.g. [Node]")
            components.append(
                ObjectMapData(
                    names=[field.name],
                    class_name=schema.objects[field.type.index].short_name,
                    deprecated="pgm_deprecated" in field.attributes,
                )
            )
        datasets.append(
            DatasetMapData(
                name=dataset_field.name, is_template="pgm_template" in dataset.attributes, components=components
            )
        )
    return AllDatasetMapData(all_datasets=datasets)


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
_NATIVE_FLAGS = {
    "cpp": "--cpp",
    "csharp": "--csharp",
    "dart": "--dart",
    "go": "--go",
    "java": "--java",
    "jsonschema": "--jsonschema",
    "kotlin": "--kotlin",
    "php": "--php",
    "python": "--python",
    "rust": "--rust",
    "swift": "--swift",
    "ts": "--ts",
}


def generate_native(languages: list[str], output_dir: Path) -> None:
    for language in languages:
        language_dir = output_dir / language
        language_dir.mkdir(parents=True, exist_ok=True)
        print(f"Generating {language} with flatc into {language_dir}")
        _run_flatc(_NATIVE_FLAGS[language], "--gen-all", "-o", str(language_dir), str(ROOT_SCHEMA))


FRONTEND = Frontend(
    name="flatbuffers",
    description="FlatBuffers schema in code_generation/schema (needs flatc)",
    load=load,
    native_languages=tuple(_NATIVE_FLAGS),
    generate_native=generate_native,
)
