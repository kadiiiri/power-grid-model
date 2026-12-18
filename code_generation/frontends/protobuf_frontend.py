# SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>
#
# SPDX-License-Identifier: MPL-2.0

"""Frontend for the Protocol Buffers schema in schema/ (the source of truth of the code generation).

The .proto files are compiled with the protoc of grpcio-tools into a FileDescriptorSet, which carries the comments
(SourceCodeInfo) and the custom options of pgm_options.proto and error_codes.proto. The descriptor set is parsed with
a descriptor pool built from itself, so that the custom options are readable without any generated _pb2 module.
"""

import os
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from importlib import resources
from pathlib import Path
from typing import Any

from frontends import Frontend
from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
from grpc_tools import protoc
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
PACKAGE = "pgm"
ERROR_CODE_ENUM = "ErrorCode"

FieldProto = descriptor_pb2.FieldDescriptorProto

# C++ type of an attribute without the cpp_type option, by protobuf type; an enum field is its enum and a bool field
# is a boolean IntS
DEFAULT_CPP_TYPES = {FieldProto.TYPE_DOUBLE: "double", FieldProto.TYPE_INT32: "ID", FieldProto.TYPE_BOOL: "IntS"}

# SourceCodeInfo paths: field numbers in FileDescriptorProto, DescriptorProto and EnumDescriptorProto
MESSAGE_TYPE_PATH = 4
ENUM_TYPE_PATH = 5
FIELD_PATH = 2
ENUM_VALUE_PATH = 2
# a SourceCodeInfo span is [start line, start column, end line, end column], without the end line if it is the same
SPAN_LENGTH_WITH_END_LINE = 4


def _proto_files() -> list[Path]:
    return sorted(SCHEMA_DIR.glob("*.proto"))


def _compile_descriptor_set() -> bytes:
    """Compile the schema into a serialized FileDescriptorSet, with comments and all imports."""
    well_known_types = resources.files("grpc_tools") / "_proto"
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "schema.binpb"
        args = [
            "protoc",
            f"--proto_path={SCHEMA_DIR}",
            f"--proto_path={well_known_types}",
            f"--descriptor_set_out={output}",
            "--include_source_info",
            "--include_imports",
            *(file.name for file in _proto_files()),
        ]
        if protoc.main(args) != 0:
            raise ValueError(f"protoc could not compile the schema in {SCHEMA_DIR}, see the errors above")
        return output.read_bytes()


class _Schema:
    """The compiled schema: the files with their options resolved, and lookup of options and comments."""

    def __init__(self, serialized: bytes):
        self.pool = descriptor_pool.DescriptorPool()
        for file in descriptor_pb2.FileDescriptorSet.FromString(serialized).file:
            self.pool.Add(file)
        # parse again with the descriptor.proto of the pool itself, which knows the custom options as extensions
        file_set_type = self.pool.FindMessageTypeByName("google.protobuf.FileDescriptorSet")
        file_set = message_factory.GetMessageClass(file_set_type).FromString(serialized)
        schema_names = {file.name for file in _proto_files()}
        self.files = [file for file in file_set.file if file.name in schema_names]
        self.comments = {
            file.name: {tuple(location.path): location for location in file.source_code_info.location}
            for file in self.files
        }

    def option(self, options: Any, name: str) -> Any:
        """The value of a custom option, or None if it is not set."""
        extension = self.pool.FindExtensionByName(f"{PACKAGE}.{name}")
        if extension.is_repeated:
            return list(options.Extensions[extension])
        return options.Extensions[extension] if options.HasExtension(extension) else None

    def description(self, file: Any, path: tuple[int, ...], name: str) -> str:
        location = self.comments[file.name].get(path)
        if location is None or not location.leading_comments.strip():
            raise ValueError(f"{file.name}: '{name}' has no description (a // comment above it)")
        return " ".join(line.strip() for line in location.leading_comments.strip().splitlines())

    def follows_directly(self, file: Any, path: tuple[int, ...], previous_path: tuple[int, ...]) -> bool:
        """Whether the declaration at path starts on the line after the one at previous_path ends."""
        start = self.comments[file.name][path].span[0]
        previous_span = self.comments[file.name][previous_path].span
        previous_end = previous_span[2] if len(previous_span) == SPAN_LENGTH_WITH_END_LINE else previous_span[0]
        return start == previous_end + 1


def _cpp_type(schema: _Schema, field: Any, name: str) -> str:
    cpp_type = schema.option(field.options, "cpp_type")
    repeated = field.label == FieldProto.LABEL_REPEATED
    if field.type in (FieldProto.TYPE_ENUM, FieldProto.TYPE_BOOL) and (cpp_type is not None or repeated):
        raise ValueError(f"Attribute '{name}' of an enum or bool type can be neither repeated nor have a cpp_type")
    if field.type == FieldProto.TYPE_ENUM:
        return field.type_name.rsplit(".", 1)[-1]
    if cpp_type is None:
        if repeated or field.type not in DEFAULT_CPP_TYPES:
            raise ValueError(f"Attribute '{name}' needs the cpp_type option")
        return DEFAULT_CPP_TYPES[field.type]
    expected = (FieldProto.TYPE_DOUBLE, True) if cpp_type.startswith("RealValue<") else (FieldProto.TYPE_INT32, False)
    if (field.type, repeated) != expected:
        proto_type = "repeated double" if expected[1] else "int32"
        raise ValueError(f"Attribute '{name}' of C++ type {cpp_type} must be declared as {proto_type}")
    return cpp_type


def _attribute_class(schema: _Schema, file: Any, message_index: int) -> AttributeClass:
    """One message is one attribute class; a field without a comment shares the description of the field above it."""
    message = file.message_type[message_index]
    attributes: list[Attribute] = []
    for field_index, field in enumerate(message.field):
        name = f"{message.name}.{field.name}"
        path = (MESSAGE_TYPE_PATH, message_index, FIELD_PATH, field_index)
        previous_path = (MESSAGE_TYPE_PATH, message_index, FIELD_PATH, field_index - 1)
        location = schema.comments[file.name][path]
        if attributes and not location.leading_comments and schema.follows_directly(file, path, previous_path):
            description = attributes[-1].description
        else:
            description = schema.description(file, path, name)
        attributes.append(
            Attribute(
                data_type=_cpp_type(schema, field, name),
                names=field.name,
                description=description,
                boolean=field.type == FieldProto.TYPE_BOOL,
            )
        )
    return AttributeClass(
        name=message.name,
        attributes=attributes,
        base=schema.option(message.options, "base"),
        is_template=bool(schema.option(message.options, "symmetry_template")),
    )


def _attribute_datasets(schema: _Schema) -> list[DatasetMetaData]:
    datasets = [
        DatasetMetaData(
            name=dataset_name,
            classes=[_attribute_class(schema, file, index) for index in range(len(file.message_type))],
        )
        for file in schema.files
        if (dataset_name := schema.option(file.options, "attribute_dataset")) is not None
    ]
    # the order of the attribute datasets does not matter for the output; sort it to be deterministic
    return sorted(datasets, key=lambda dataset: dataset.name)


def _dataset_maps(schema: _Schema) -> AllDatasetMapData:
    """Every message with the dataset option is a dataset; each of its fields is a component."""
    return AllDatasetMapData(
        all_datasets=[
            DatasetMapData(
                name=dataset_name,
                is_template=bool(schema.option(message.options, "symmetry_template")),
                components=[
                    ObjectMapData(
                        names=[field.name],
                        class_name=field.type_name.rsplit(".", 1)[-1],
                        deprecated=field.options.deprecated,
                    )
                    for field in message.field
                ],
            )
            for file in schema.files
            for message in file.message_type
            if (dataset_name := schema.option(message.options, "dataset")) is not None
        ]
    )


def _error_codes(schema: _Schema) -> ErrorCodeMetaData:
    file, enum_index = next(
        (file, index)
        for file in schema.files
        for index, enum in enumerate(file.enum_type)
        if enum.name == ERROR_CODE_ENUM
    )
    values = file.enum_type[enum_index].value
    names_by_number = {value.number: value.name for value in values}
    error_options = {value.name: schema.option(value.options, "error") for value in values}
    base_types = {
        name: names_by_number[options.base_type] if options is not None and options.HasField("base_type") else None
        for name, options in error_options.items()
    }
    level_n_bits = schema.option(file.options, "error_code_level_n_bits")
    max_bits = schema.option(file.options, "error_code_max_bits")
    if level_n_bits is None or max_bits is None:
        raise ValueError(f"{file.name}: set the error_code_level_n_bits and error_code_max_bits options")

    def depth(name: str) -> int:
        ancestors = 0
        base = base_types[name]
        while base is not None:
            ancestors += 1
            if ancestors > len(values):
                raise ValueError(f"The base types of error code '{name}' form a cycle")
            base = base_types[base]
        return ancestors

    error_codes = []
    for value_index, value in enumerate(values):
        options = error_options[value.name]
        path = (ENUM_TYPE_PATH, enum_index, ENUM_VALUE_PATH, value_index)
        error_codes.append(
            ErrorCodeData(
                name=value.name,
                index=(value.number >> (level_n_bits * depth(value.name))) & ((1 << level_n_bits) - 1),
                value=f"0x{value.number:08X}",
                description=schema.description(file, path, value.name),
                base_type=base_types[value.name],
                user_type=(options.user_type or None) if options is not None else None,
                public=not (options is not None and options.internal),
            )
        )
    return ErrorCodeMetaData(
        error_code_level_n_bits=level_n_bits,
        error_code_max_bits=max_bits,
        error_codes=error_codes,
        exception_mappings=[
            ExceptionMappingData(exception=mapping.exception, error_code=names_by_number[mapping.error_code])
            for mapping in schema.option(file.options, "exception_mapping")
        ],
    )


def _enum(schema: _Schema, file: Any, enum_index: int) -> EnumData:
    """An enum of the core; its values are prefixed with '<enum name>_' because protobuf scopes them to the package."""
    enum = file.enum_type[enum_index]
    prefix = f"{enum.name}_"
    values = []
    for value_index, value in enumerate(enum.value):
        path = (ENUM_TYPE_PATH, enum_index, ENUM_VALUE_PATH, value_index)
        if not value.name.startswith(prefix):
            raise ValueError(f"{file.name}: the value '{value.name}' of enum '{enum.name}' must start with '{prefix}'")
        deprecation = schema.option(value.options, "deprecation_message")
        if bool(deprecation) != value.options.deprecated:
            raise ValueError(f"{file.name}: '{value.name}' needs both deprecated = true and a deprecation_message")
        values.append(
            EnumValueData(
                name=value.name.removeprefix(prefix),
                value=value.number,
                description=schema.description(file, path, value.name),
                deprecated=deprecation or None,
            )
        )
    return EnumData(
        name=enum.name, description=schema.description(file, (ENUM_TYPE_PATH, enum_index), enum.name), values=values
    )


def _enums(schema: _Schema) -> list[EnumData]:
    """Every enum other than ErrorCode is an enum of the core that attributes use as data type."""
    return [
        _enum(schema, file, enum_index)
        for file in schema.files
        for enum_index, enum in enumerate(file.enum_type)
        if enum.name != ERROR_CODE_ENUM
    ]


def load() -> SchemaModel:
    schema = _Schema(_compile_descriptor_set())
    return SchemaModel(
        attribute_datasets=_attribute_datasets(schema),
        dataset_maps=_dataset_maps(schema),
        error_codes=_error_codes(schema),
        enums=_enums(schema),
        source_files=[str(file) for file in _proto_files()],
    )


# Native generation: protoc's own generators. They produce (de)serializable message classes of the schema, which the
# files of this repository do not use. Kotlin builds on the Java classes, so it gets both.
NATIVE_ARGUMENTS = {
    "cpp": ["--cpp_out={out}"],
    "java": ["--java_out={out}"],
    "kotlin": ["--java_out={out}", "--kotlin_out={out}"],
    "python": ["--python_out={out}", "--pyi_out={out}"],
    # the Rust generator is experimental and needs to know the crate of every imported file
    "rust": ["--rust_out={out}", "--rust_opt=experimental-codegen=enabled,kernel=upb,crate_mapping={crate_mapping}"],
}
RUST_CRATE_MAPPING = "protobuf_well_known_types\n1\ngoogle/protobuf/descriptor.proto\n"


def _find_protoc() -> str:
    """The full protoc (the one of grpcio-tools only generates Python), from $PROTOC or the PATH."""
    found = os.environ.get("PROTOC") or shutil.which("protoc")
    if found is None:
        raise RuntimeError(
            "Native generation needs protoc with the generators of all languages (see "
            "https://github.com/protocolbuffers/protobuf/releases): put it on the PATH or set PROTOC to its path"
        )
    return found


def generate_native(languages: Sequence[str], out_dir: Path) -> None:
    executable = _find_protoc()
    with tempfile.TemporaryDirectory() as tmp:
        crate_mapping = Path(tmp) / "crate_mapping.txt"
        crate_mapping.write_text(RUST_CRATE_MAPPING)
        for language in languages:
            out = out_dir / language
            if out.exists():
                shutil.rmtree(out)
            out.mkdir(parents=True)
            arguments = [arg.format(out=out, crate_mapping=crate_mapping) for arg in NATIVE_ARGUMENTS[language]]
            files = [file.name for file in _proto_files()]
            subprocess.run(  # noqa: S603 # protoc as configured by the developer, fixed arguments
                [executable, f"--proto_path={SCHEMA_DIR}", *arguments, *files], check=True
            )
            print(f"Generated {language} with {executable} into {out}")


FRONTEND = Frontend(
    name="protobuf",
    description="Protocol Buffers schema in code_generation/schema",
    load=load,
    native_languages=tuple(NATIVE_ARGUMENTS),
    generate_native=generate_native,
)
