# SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>
#
# SPDX-License-Identifier: MPL-2.0

"""Frontend for the Protocol Buffers schema in schema/ (the source of truth of the code generation).

The .proto files are compiled with the protoc of grpcio-tools into a FileDescriptorSet, which carries the comments
(SourceCodeInfo) and the custom options of pgm_options.proto and error_codes.proto. The descriptor set is parsed with
a descriptor pool built from itself, so that the custom options are readable without any generated _pb2 module.

The schema is shaped so that protoc's own generators (--native) give a usable data model (see NATIVE_JAVA.md): a
message repeats the attributes of its base, a symmetry template is a Sym and an Asym message, the input and update
attributes are optional and the enum values are UPPER_SNAKE_CASE. This frontend checks that shape and reads the same
model from it as from the attribute classes of the core: a class with only its own attributes, one per template.
"""

import os
import re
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
# the message of an asymmetric value (RealValue<asymmetric_t>, or RealValue<sym> in an Asym message)
THREE_PHASE = f".{PACKAGE}.ThreePhase"
# the name prefixes of the two messages of a symmetry template, e.g. SymLoadGenInput and AsymLoadGenInput
SYMMETRIC = "Sym"
ASYMMETRIC = "Asym"
# in these datasets every attribute but the ID is optional: an unset attribute is not specified
NULLABLE_DATASETS = ("input", "update")
ID_ATTRIBUTE = "id"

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


def _variant(message: Any, is_template: bool) -> str | None:
    """SYMMETRIC or ASYMMETRIC for a message of a symmetry template (Sym<name> or Asym<name>), else None."""
    if not is_template:
        return None
    variant = next((prefix for prefix in (ASYMMETRIC, SYMMETRIC) if message.name.startswith(prefix)), None)
    if variant is None:
        raise ValueError(f"'{message.name}' has the symmetry_template option: name it Sym<name> and Asym<name>")
    return variant


def _cpp_type(schema: _Schema, field: Any, name: str, variant: str | None) -> str:
    cpp_type = schema.option(field.options, "cpp_type")
    if field.label == FieldProto.LABEL_REPEATED:
        raise ValueError(f"Attribute '{name}' cannot be repeated")
    if field.type in (FieldProto.TYPE_ENUM, FieldProto.TYPE_BOOL, FieldProto.TYPE_MESSAGE) and cpp_type is not None:
        raise ValueError(f"Attribute '{name}' of an enum, bool or ThreePhase type cannot have a cpp_type")
    if field.type == FieldProto.TYPE_ENUM:
        return field.type_name.rsplit(".", 1)[-1]
    if field.type == FieldProto.TYPE_MESSAGE:
        if field.type_name != THREE_PHASE or variant == SYMMETRIC:
            raise ValueError(f"Attribute '{name}' can only be a ThreePhase message, and not in a Sym message")
        return "RealValue<sym>" if variant == ASYMMETRIC else "RealValue<asymmetric_t>"
    if cpp_type is None:
        if field.type not in DEFAULT_CPP_TYPES:
            raise ValueError(f"Attribute '{name}' needs the cpp_type option")
        return DEFAULT_CPP_TYPES[field.type]
    if cpp_type.startswith("RealValue<"):
        if cpp_type != "RealValue<sym>" or variant != SYMMETRIC or field.type != FieldProto.TYPE_DOUBLE:
            raise ValueError(
                f"Attribute '{name}' of C++ type {cpp_type}: declare RealValue<sym> as a double with this cpp_type in "
                "the Sym message and as a ThreePhase in the Asym message, and RealValue<asymmetric_t> as a ThreePhase"
            )
        return cpp_type
    if field.type != FieldProto.TYPE_INT32:
        raise ValueError(f"Attribute '{name}' of C++ type {cpp_type} must be declared as int32")
    return cpp_type


def _descriptions(schema: _Schema, file: Any, message_index: int, start: int, stop: int) -> list[str]:
    """The descriptions of the fields start..stop-1; a field without a comment shares the one of the field above it."""
    message = file.message_type[message_index]
    descriptions: list[str] = []
    for field_index in range(start, stop):
        path = (MESSAGE_TYPE_PATH, message_index, FIELD_PATH, field_index)
        previous_path = (MESSAGE_TYPE_PATH, message_index, FIELD_PATH, field_index - 1)
        location = schema.comments[file.name][path]
        if descriptions and not location.leading_comments and schema.follows_directly(file, path, previous_path):
            descriptions.append(descriptions[-1])
        else:
            descriptions.append(schema.description(file, path, f"{message.name}.{message.field[field_index].name}"))
    return descriptions


def _check_presence(field: Any, name: str, dataset_name: str) -> None:
    """Input and update attributes other than the ID have presence (are optional), so that unset is "not specified"."""
    has_presence = field.proto3_optional or field.type == FieldProto.TYPE_MESSAGE
    if dataset_name in NULLABLE_DATASETS and has_presence != (field.name != ID_ATTRIBUTE):
        raise ValueError(f"Attribute '{name}' of dataset '{dataset_name}' must be optional, unless it is the ID")
    if dataset_name not in NULLABLE_DATASETS and field.proto3_optional:
        raise ValueError(f"Attribute '{name}' of dataset '{dataset_name}' cannot be optional")


def _inherited_count(schema: _Schema, file: Any, message_index: int) -> int:
    """The number of fields that repeat the attributes of the base class, after checking that they match them."""
    message = file.message_type[message_index]
    base_name = schema.option(message.options, "base")
    if base_name is None:
        return 0
    base_index = next((index for index, base in enumerate(file.message_type) if base.name == base_name), None)
    if base_index is None:
        raise ValueError(f"{file.name}: the base '{base_name}' of '{message.name}' must be a message of this file")
    base_fields = file.message_type[base_index].field
    count = len(base_fields)
    if list(message.field[:count]) != list(base_fields) or _descriptions(
        schema, file, message_index, 0, count
    ) != _descriptions(schema, file, base_index, 0, count):
        raise ValueError(
            f"{file.name}: '{message.name}' must start with the fields of its base '{base_name}', with the same names, "
            "types, numbers, options and comments (protobuf has no inheritance)"
        )
    return count


def _attribute_class(
    schema: _Schema, file: Any, message_index: int, dataset_name: str
) -> tuple[AttributeClass, str | None]:
    """One message is one attribute class, or one variant of a symmetry template; only its own attributes count."""
    message = file.message_type[message_index]
    is_template = bool(schema.option(message.options, "symmetry_template"))
    variant = _variant(message, is_template)
    start = _inherited_count(schema, file, message_index)
    descriptions = _descriptions(schema, file, message_index, start, len(message.field))
    attributes = []
    for field, description in zip(message.field[start:], descriptions, strict=True):
        name = f"{message.name}.{field.name}"
        _check_presence(field, name, dataset_name)
        attributes.append(
            Attribute(
                data_type=_cpp_type(schema, field, name, variant),
                names=field.name,
                description=description,
                boolean=field.type == FieldProto.TYPE_BOOL,
            )
        )
    attribute_class = AttributeClass(
        name=message.name.removeprefix(variant or ""),
        attributes=attributes,
        base=schema.option(message.options, "base"),
        is_template=is_template,
    )
    return attribute_class, variant


def _attribute_classes(schema: _Schema, file: Any, dataset_name: str) -> list[AttributeClass]:
    """The classes in the order of the file; a symmetry template is its Sym message, checked against the Asym one."""
    classes = []
    variants: dict[str, dict[str, AttributeClass]] = {}
    for message_index in range(len(file.message_type)):
        attribute_class, variant = _attribute_class(schema, file, message_index, dataset_name)
        if variant is not None:
            variants.setdefault(attribute_class.name, {})[variant] = attribute_class
        if variant != ASYMMETRIC:
            classes.append(attribute_class)
    for name, pair in variants.items():
        if set(pair) != {SYMMETRIC, ASYMMETRIC} or pair[SYMMETRIC] != pair[ASYMMETRIC]:
            raise ValueError(
                f"{file.name}: the symmetry template '{name}' needs the messages Sym{name} and Asym{name}, which "
                "differ only in the type of the RealValue<sym> attributes (double in Sym, ThreePhase in Asym)"
            )
    return classes


def _attribute_datasets(schema: _Schema) -> list[DatasetMetaData]:
    datasets = [
        DatasetMetaData(name=dataset_name, classes=_attribute_classes(schema, file, dataset_name))
        for file in schema.files
        if (dataset_name := schema.option(file.options, "attribute_dataset")) is not None
    ]
    # the order of the attribute datasets does not matter for the output; sort it to be deterministic
    return sorted(datasets, key=lambda dataset: dataset.name)


def _component(schema: _Schema, messages: dict[str, Any], field: Any, dataset_variant: str | None) -> ObjectMapData:
    """A component; a symmetry template has the variant of the dataset (sym_output) or of the component (sym_load)."""
    message = messages[field.type_name]
    variant = _variant(message, bool(schema.option(message.options, "symmetry_template")))
    expected = dataset_variant or next(
        (prefix for prefix in (SYMMETRIC, ASYMMETRIC) if field.name.startswith(f"{prefix.lower()}_")), None
    )
    if variant is not None and variant != expected:
        raise ValueError(
            f"Component '{field.name}' of type {message.name} must be of the variant of its dataset "
            "(Sym/AsymOutputDataset) or of its name (sym_/asym_)"
        )
    return ObjectMapData(
        names=[field.name], class_name=message.name.removeprefix(variant or ""), deprecated=field.options.deprecated
    )


def _dataset_maps(schema: _Schema) -> AllDatasetMapData:
    """Every message with the dataset option is a dataset; each of its fields is a component.

    A dataset templated on the symmetry is its Sym message, checked against the Asym one.
    """
    messages = {f".{PACKAGE}.{message.name}": message for file in schema.files for message in file.message_type}
    datasets: list[DatasetMapData] = []
    sym_datasets: dict[str, DatasetMapData] = {}
    for file in schema.files:
        for message in file.message_type:
            dataset_name = schema.option(message.options, "dataset")
            if dataset_name is None:
                continue
            is_template = bool(schema.option(message.options, "symmetry_template"))
            variant = _variant(message, is_template)
            dataset = DatasetMapData(
                name=dataset_name,
                is_template=is_template,
                components=[_component(schema, messages, field, variant) for field in message.field],
            )
            if variant == ASYMMETRIC:
                if sym_datasets.get(dataset_name) != dataset:
                    sym_name = SYMMETRIC + message.name.removeprefix(variant)
                    raise ValueError(f"Dataset '{message.name}' must follow {sym_name} and match it")
            else:
                datasets.append(dataset)
                if variant == SYMMETRIC:
                    sym_datasets[dataset_name] = dataset
    return AllDatasetMapData(all_datasets=datasets)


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
    """An enum of the core; its values are prefixed with the enum name because protobuf scopes them to the package.

    The values are in UPPER_SNAKE_CASE, e.g. LOAD_GEN_TYPE_CONST_POWER of LoadGenType is const_power in the model.
    """
    enum = file.enum_type[enum_index]
    prefix = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", enum.name).upper() + "_"
    values = []
    for value_index, value in enumerate(enum.value):
        path = (ENUM_TYPE_PATH, enum_index, ENUM_VALUE_PATH, value_index)
        if not value.name.startswith(prefix) or value.name != value.name.upper():
            raise ValueError(
                f"{file.name}: the value '{value.name}' of enum '{enum.name}' must be in UPPER_SNAKE_CASE and start "
                f"with '{prefix}'"
            )
        deprecation = schema.option(value.options, "deprecation_message")
        if bool(deprecation) != value.options.deprecated:
            raise ValueError(f"{file.name}: '{value.name}' needs both deprecated = true and a deprecation_message")
        values.append(
            EnumValueData(
                name=value.name.removeprefix(prefix).lower(),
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
