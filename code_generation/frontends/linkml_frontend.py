# SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>
#
# SPDX-License-Identifier: MPL-2.0

"""Frontend for the LinkML schema in schema/ (https://linkml.io), the source of truth of the code generation.

How the schema maps onto the SchemaModel (see schema/power_grid_model.yaml for the conventions):
* attribute classes: the LinkML classes in the subset (in_subset) input, output or update; is_a is the base class, the
  inline attributes are the own attributes. The range of an attribute is a type, whose annotation cpp_type is the C++
  data type (the attribute is a boolean if the type derives from boolean), a value class with annotation cpp_type
  (ThreePhase), or an enum of the core;
* asymmetric variants: a class with annotation asymmetric_variant_of is the asymmetric form of a class that is templated
  on the symmetry (is_template), for LinkML's own generators, which have no templates; it is not part of the
  SchemaModel, but it must repeat the template class with ThreePhase as range instead of RealValue. A dataset that
  ranges over a variant uses the template class;
* enums: the LinkML enums with the annotation underlying_type (IntS); the annotation value of a permissible value is
  its C++ value, and deprecated its deprecation message;
* datasets: the classes that are a Dataset (is_a); their attributes are the components, the range is the attribute
  class;
* error codes: the permissible values of the enum ErrorCode; exception mappings: those of the enum CoreException.
"""

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from frontends import Frontend
from linkml_runtime.linkml_model.meta import ClassDefinition, Element, PermissibleValue
from linkml_runtime.utils.schemaview import SchemaView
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
SCHEMA_FILE = SCHEMA_DIR / "power_grid_model.yaml"

DATASET_BASE_CLASS = "Dataset"
ERROR_CODE_ENUM = "ErrorCode"
EXCEPTION_ENUM = "CoreException"
ENUM_UNDERLYING_TYPE = "IntS"  # the C++ type that stores the enums of the core, see model.py
VARIANT_ANNOTATION = "asymmetric_variant_of"
# in an asymmetric variant, the attributes with range SYMMETRIC_RANGE of the template class have ASYMMETRIC_RANGE
SYMMETRIC_RANGE = "RealValue"
ASYMMETRIC_RANGE = "ThreePhase"


def _annotation(element: Element | PermissibleValue, tag: str, default: Any = None) -> Any:
    annotation = element.annotations.get(tag)
    return default if annotation is None else annotation.value


def _optional_str(value: Any) -> str | None:
    # LinkML wraps names and values in str subclasses; the IR holds plain strings
    return None if value is None else str(value)


def _snake_case(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def _attribute(view: SchemaView, owner: str, name: str, range_name: str | None, description: str) -> Attribute:
    value_class = view.get_class(range_name) if range_name else None
    if value_class is not None:
        if _annotation(value_class, "cpp_type") is None:
            raise ValueError(f"Attribute '{owner}.{name}' has class '{range_name}' as range, which has no cpp_type")
        return Attribute(data_type=str(_annotation(value_class, "cpp_type")), names=name, description=description)
    enum_definition = view.get_enum(range_name) if range_name else None
    if enum_definition is not None:
        if _annotation(enum_definition, "underlying_type") is None:
            raise ValueError(f"Attribute '{owner}.{name}' has enum '{range_name}' as range, which is not an IntS enum")
        return Attribute(data_type=str(range_name), names=name, description=description)
    type_definition = view.get_type(range_name) if range_name else None
    if type_definition is None:
        raise ValueError(f"Attribute '{owner}.{name}' must have a type or an enum as range, not '{range_name}'")
    return Attribute(
        data_type=str(_annotation(type_definition, "cpp_type", type_definition.name)),
        names=name,
        description=description,
        boolean="boolean" in view.type_ancestors(range_name),
    )


def _attribute_class(view: SchemaView, class_definition: ClassDefinition) -> AttributeClass:
    return AttributeClass(
        name=str(class_definition.name),
        base=_optional_str(class_definition.is_a),
        is_template=_annotation(class_definition, "is_template", default=False),
        # one Attribute per LinkML attribute (the JSON data could group several names)
        attributes=[
            _attribute(view, class_definition.name, str(name), attribute.range, str(attribute.description))
            for name, attribute in class_definition.attributes.items()
        ],
    )


def _enums(view: SchemaView) -> list[EnumData]:
    enums = []
    # all_enums() lists the enums in declaration order, like all_classes()
    for enum_name in view.all_enums():
        enum_definition = view.get_enum(enum_name)
        underlying_type = _annotation(enum_definition, "underlying_type")
        if underlying_type is None:
            continue  # not an enum of the attributes, e.g. ErrorCode
        if underlying_type != ENUM_UNDERLYING_TYPE:
            raise ValueError(f"Enum '{enum_name}' must have {ENUM_UNDERLYING_TYPE} as underlying_type")
        values = enum_definition.permissible_values
        if missing := [str(name) for name, value in values.items() if _annotation(value, "value") is None]:
            raise ValueError(f"Values {missing} of enum '{enum_name}' have no annotation value")
        enums.append(
            EnumData(
                name=str(enum_name),
                description=str(enum_definition.description),
                values=[
                    EnumValueData(
                        name=str(name),
                        value=int(_annotation(value, "value")),
                        description=_optional_str(value.description),
                        deprecated=_optional_str(value.deprecated),
                    )
                    for name, value in values.items()
                ],
            )
        )
    return enums


def _attribute_datasets(view: SchemaView, classes: list[ClassDefinition]) -> list[DatasetMetaData]:
    for class_definition in classes:
        if len(class_definition.in_subset) != 1:
            raise ValueError(
                f"Attribute class '{class_definition.name}' must be in exactly one subset (input, output or update)"
            )
    return [
        DatasetMetaData(
            name=str(subset),
            classes=[_attribute_class(view, cls) for cls in classes if cls.in_subset[0] == subset],
        )
        for subset in view.all_subsets()
    ]


def _template_name(view: SchemaView, class_name: str) -> str:
    """The name of the template class of an asymmetric variant, or the class name itself."""
    return str(_annotation(view.get_class(class_name), VARIANT_ANNOTATION, default=class_name))


def _check_variant(view: SchemaView, variant: ClassDefinition) -> None:
    """Checks that an asymmetric variant repeats its template class (or dataset), the only source of the IR."""
    template = view.get_class(_annotation(variant, VARIANT_ANNOTATION))
    where = f"Asymmetric variant '{variant.name}'"
    if template is None or not _annotation(template, "is_template", default=False):
        raise ValueError(f"{where} must name a class with is_template as {VARIANT_ANNOTATION}")
    if (variant.is_a, list(variant.in_subset)) != (template.is_a, list(template.in_subset)):
        raise ValueError(f"{where} must have the is_a and in_subset of '{template.name}'")
    is_dataset = template.is_a == DATASET_BASE_CLASS

    def expected_range(range_name: str | None) -> str | None:
        if is_dataset:  # a component of the asymmetric dataset has the asymmetric variant of a templated class
            variants = [
                name
                for name in view.all_classes()
                if _annotation(view.get_class(name), VARIANT_ANNOTATION) == range_name
            ]
            return variants[0] if variants else range_name
        return ASYMMETRIC_RANGE if range_name == SYMMETRIC_RANGE else range_name

    def shape(cls: ClassDefinition, ranges: Callable[[str | None], str | None]) -> list[tuple]:
        return [
            (str(name), ranges(a.range), a.description, a.required, a.multivalued, a.deprecated)
            for name, a in cls.attributes.items()
        ]

    if shape(variant, lambda r: r) != shape(template, expected_range):
        raise ValueError(
            f"{where} must repeat the attributes of '{template.name}', with {ASYMMETRIC_RANGE} instead of "
            f"{SYMMETRIC_RANGE}, or the asymmetric variants of its component classes"
        )


def _dataset(view: SchemaView, dataset_class: ClassDefinition) -> DatasetMapData:
    return DatasetMapData(
        name=_snake_case(dataset_class.name.removesuffix(DATASET_BASE_CLASS)),
        is_template=_annotation(dataset_class, "is_template", default=False),
        # one entry per component (the JSON data grouped components that share an attribute class)
        components=[
            ObjectMapData(
                names=[str(name)],
                class_name=_template_name(view, str(component.range)),
                deprecated=component.deprecated is not None,
            )
            for name, component in dataset_class.attributes.items()
        ],
    )


def _error_codes(view: SchemaView) -> ErrorCodeMetaData:
    error_code_enum = view.get_enum(ERROR_CODE_ENUM)
    level_n_bits = int(_annotation(error_code_enum, "level_n_bits"))
    values = error_code_enum.permissible_values

    def depth(name: str) -> int:
        base = values[name].is_a
        if base is not None and base not in values:
            raise ValueError(f"Error code '{name}' has an unknown base type '{base}'")
        return 0 if base is None else depth(base) + 1

    error_codes = []
    for name, value in values.items():
        hex_value = str(_annotation(value, "value"))
        error_codes.append(
            ErrorCodeData(
                name=str(name),
                # the index is the level of the value at the depth of the error code; model.py validates the hierarchy
                index=(int(hex_value, 16) >> (level_n_bits * depth(name))) & ((1 << level_n_bits) - 1),
                value=hex_value,
                description=str(value.description),
                base_type=_optional_str(value.is_a),
                user_type=_optional_str(_annotation(value, "user_type")),
                public=_annotation(value, "public", default=True),
            )
        )
    return ErrorCodeMetaData(
        error_code_level_n_bits=level_n_bits,
        error_code_max_bits=int(_annotation(error_code_enum, "max_bits")),
        error_codes=error_codes,
        exception_mappings=[
            ExceptionMappingData(exception=str(name), error_code=str(_annotation(value, "error_code")))
            for name, value in view.get_enum(EXCEPTION_ENUM).permissible_values.items()
        ],
    )


def load() -> SchemaModel:
    view = SchemaView(str(SCHEMA_FILE))
    # all_classes() lists the classes in declaration order, following the imports of power_grid_model.yaml
    classes = [view.get_class(name) for name in view.all_classes()]
    variants = [cls for cls in classes if _annotation(cls, VARIANT_ANNOTATION) is not None]
    for variant in variants:
        _check_variant(view, variant)
    # leave out the asymmetric variants, and the value classes (ThreePhase), which are attribute types (see _attribute)
    variant_names = {cls.name for cls in variants}
    classes = [cls for cls in classes if cls.name not in variant_names and _annotation(cls, "cpp_type") is None]
    dataset_classes = [cls for cls in classes if cls.is_a == DATASET_BASE_CLASS]
    attribute_classes = [cls for cls in classes if DATASET_BASE_CLASS not in (cls.name, cls.is_a)]
    return SchemaModel(
        attribute_datasets=_attribute_datasets(view, attribute_classes),
        dataset_maps=AllDatasetMapData(all_datasets=[_dataset(view, cls) for cls in dataset_classes]),
        error_codes=_error_codes(view),
        enums=_enums(view),
        source_files=[str(SCHEMA_DIR / f"{name}.yaml") for name in view.imports_closure() if ":" not in name],
    )


# gen-java: one package for all classes, written to its directory (see NATIVE_JAVA.md). Enums stay strings: gen-java's
# --true-enums would give enum types, but their template needs jackson-annotations (com.fasterxml...JsonCreator).
JAVA_PACKAGE = "org.lfenergy.pgm.linkml"

# language -> output file name (None: the generator writes a directory)
NATIVE_OUTPUTS: dict[str, str | None] = {
    "cpp": "power_grid_model.hpp",
    "doc": None,
    "go": "power_grid_model.go",
    "java": None,
    "json-schema": "power_grid_model.schema.json",
    "protobuf": "power_grid_model.proto",
    "python": "power_grid_model.py",
    "rust": "power_grid_model.rs",
    "typescript": "power_grid_model.ts",
}


def _native_generator(language: str) -> Callable[[str, Path], Any]:
    """A function(schema file, output path) that runs the LinkML generator for the language."""
    # imported lazily: the generators need the full linkml package, load() only linkml_runtime
    from linkml.generators.cppgen import CppGenerator  # noqa: PLC0415
    from linkml.generators.docgen import DocGenerator  # noqa: PLC0415
    from linkml.generators.golanggen import GolangGenerator  # noqa: PLC0415
    from linkml.generators.javagen import JavaGenerator  # noqa: PLC0415
    from linkml.generators.jsonschemagen import JsonSchemaGenerator  # noqa: PLC0415
    from linkml.generators.protogen import ProtoGenerator  # noqa: PLC0415
    from linkml.generators.pydanticgen import PydanticGenerator  # noqa: PLC0415
    from linkml.generators.rustgen import RustGenerator  # noqa: PLC0415
    from linkml.generators.typescriptgen import TypescriptGenerator  # noqa: PLC0415

    def to_file(generator: type) -> Callable[[str, Path], Any]:
        return lambda schema, path: path.write_text(generator(schema).serialize(), encoding="utf-8")

    generators: dict[str, Callable[[str, Path], Any]] = {
        "cpp": to_file(CppGenerator),
        "doc": lambda schema, path: DocGenerator(schema).serialize(directory=str(path)),
        "go": to_file(GolangGenerator),
        "java": lambda schema, path: JavaGenerator(schema, package=JAVA_PACKAGE).serialize(
            path / JAVA_PACKAGE.replace(".", "/")
        ),
        "json-schema": to_file(JsonSchemaGenerator),
        "protobuf": to_file(ProtoGenerator),
        "python": to_file(PydanticGenerator),
        "rust": lambda schema, path: RustGenerator(schema, mode="file").serialize(path, force=True),
        "typescript": to_file(TypescriptGenerator),
    }
    return generators[language]


def generate_native(languages: list[str], out_dir: Path) -> None:
    """Run LinkML's own generators (gen-java, gen-pydantic, ...) on the schema, into out_dir/<language>."""
    for language in languages:
        file_name = NATIVE_OUTPUTS[language]
        output_path = out_dir / language if file_name is None else out_dir / language / file_name
        (output_path if file_name is None else output_path.parent).mkdir(parents=True, exist_ok=True)
        print(f"Generating with LinkML ({language}): {output_path}")
        _native_generator(language)(str(SCHEMA_FILE), output_path)


FRONTEND = Frontend(
    name="linkml",
    description="LinkML schema in code_generation/schema",
    load=load,
    native_languages=tuple(NATIVE_OUTPUTS),
    generate_native=generate_native,
)
