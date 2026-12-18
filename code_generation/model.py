# SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>
#
# SPDX-License-Identifier: MPL-2.0

"""Validate a SchemaModel and derive the data that the templates are rendered with.

This module is independent of the schema language: it only sees the IR from meta_data.py.
"""

from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from meta_data import (
    AttributeClass,
    DatasetMetaData,
    EnumData,
    ErrorCodeData,
    ExceptionMappingData,
    SchemaModel,
)

NA_INT_S = -128  # na_IntS: the "not available" value of an IntS (and of the enums stored as IntS)


def _data_type_nan(data_type: str):
    if data_type == "ID":
        return "na_IntID"
    if data_type == "double" or "RealValue" in data_type:
        return "nan"
    if data_type == "IntS":
        return "na_IntS"
    return f"static_cast<{data_type}>(na_IntS)"


def _categorize_error_codes(
    error_codes: list[ErrorCodeData], level_n_bits: int, max_bits: int
) -> dict[str, list[ErrorCodeData]]:
    """Validate the error code hierarchy and group every top-level error code with all of its descendants.

    The value of an error code at depth d is the value of its base type plus its index shifted by d bytes, e.g.
    0x00010305 is index 1 under 0x00000305, which is index 3 under 0x00000005.
    The numeric values are public contract, so any inconsistency is an error.
    """
    if level_n_bits <= 0 or max_bits <= 0 or max_bits % level_n_bits != 0:
        raise ValueError(
            f"error_code_max_bits ({max_bits}) must be a positive multiple of error_code_level_n_bits ({level_n_bits})"
        )
    max_depth = max_bits // level_n_bits
    max_index = (1 << level_n_bits) - 1

    by_name: dict[str, ErrorCodeData] = {}
    depths: dict[str, int] = {}
    roots: dict[str, str] = {}
    names_by_value: dict[int, str] = {}
    categories: dict[str, list[ErrorCodeData]] = {}

    for error_code in error_codes:
        name = error_code.name
        if name in by_name:
            raise ValueError(f"Duplicate error code name: {name}")

        if error_code.base_type is None:
            depth = 0
            base_value = 0
            roots[name] = name
            min_index = 0
        else:
            base = by_name.get(error_code.base_type)
            if base is None:
                raise ValueError(
                    f"Base type '{error_code.base_type}' of error code '{name}' must be declared before it"
                )
            depth = depths[base.name] + 1
            base_value = int(base.value, 16)
            roots[name] = roots[base.name]
            min_index = 1

        if depth >= max_depth:
            raise ValueError(f"Error code '{name}' is nested too deeply (maximum depth is {max_depth})")
        if not min_index <= error_code.index <= max_index:
            raise ValueError(
                f"Index {error_code.index} of error code '{name}' is out of range [{min_index}, {max_index}]"
            )

        value = int(error_code.value, 16)
        if value >= 1 << max_bits:
            raise ValueError(f"Value {error_code.value} of error code '{name}' exceeds {max_bits} bits")
        expected_value = base_value | (error_code.index << (level_n_bits * depth))
        if value != expected_value:
            raise ValueError(
                f"Value {error_code.value} of error code '{name}' does not match its hierarchy; "
                f"expected 0x{expected_value:08X}"
            )
        if value in names_by_value:
            raise ValueError(
                f"Error codes '{names_by_value[value]}' and '{name}' have the same value {error_code.value}"
            )

        by_name[name] = error_code
        depths[name] = depth
        names_by_value[value] = name
        categories.setdefault(roots[name], []).append(error_code)

    return categories


def _validate_exception_mappings(exception_mappings: list[ExceptionMappingData], error_codes: list[ErrorCodeData]):
    known_error_codes = {error_code.name for error_code in error_codes}
    for mapping in exception_mappings:
        if mapping.error_code not in known_error_codes:
            raise ValueError(f"Exception '{mapping.exception}' is mapped to unknown error code '{mapping.error_code}'")


def _resolve_api_error_codes(error_codes: list[ErrorCodeData]) -> dict[str, ErrorCodeData]:
    """Map each error code name to the nearest (self or ancestor) error code that is public in the C++ API."""
    by_name = {error_code.name: error_code for error_code in error_codes}
    api_error_codes = {}
    for error_code in error_codes:
        resolved = error_code
        while not resolved.public:
            if resolved.base_type is None:
                raise ValueError(f"Non-public error code '{resolved.name}' must have a base type")
            resolved = by_name[resolved.base_type]
        api_error_codes[error_code.name] = resolved
    return api_error_codes


def _resolve_attribute_classes(dataset: DatasetMetaData) -> DatasetMetaData:
    """Flatten the attribute lists and add the attributes inherited from the base classes."""
    dataset = deepcopy(dataset)
    by_name: dict[str, AttributeClass] = {}
    for attribute_class in dataset.classes:
        if attribute_class.name in by_name:
            raise ValueError(f"Duplicate attribute class '{attribute_class.name}' in dataset '{dataset.name}'")
        if attribute_class.is_template:
            attribute_class.full_name = f"{attribute_class.name}<sym>"
            attribute_class.specification_names = [
                f"{attribute_class.name}<symmetric_t>",
                f"{attribute_class.name}<asymmetric_t>",
                f"Sym{attribute_class.name}",
                f"Asym{attribute_class.name}",
            ]
        else:
            attribute_class.full_name = attribute_class.name
            attribute_class.specification_names = [attribute_class.name]
        new_attribute_list = []
        for attribute in attribute_class.attributes:
            attribute.nan_value = _data_type_nan(attribute.data_type)
            if isinstance(attribute.names, str):
                new_attribute_list.append(attribute)
            else:
                # flatten list
                for name in attribute.names:
                    new_attribute = deepcopy(attribute)
                    new_attribute.names = name
                    new_attribute_list.append(new_attribute)
        attribute_class.attributes = new_attribute_list
        # get full attribute
        if attribute_class.base is not None:
            base_class = by_name.get(attribute_class.base)
            if base_class is None:
                raise ValueError(
                    f"Base class '{attribute_class.base}' of '{attribute_class.name}' must be declared before it"
                )
            assert base_class.full_attributes is not None  # noqa: S101
            assert base_class.base_attributes is not None  # noqa: S101
            attribute_class.full_attributes = base_class.full_attributes + attribute_class.attributes
            attribute_class.base_attributes = base_class.base_attributes.copy()
            attribute_class.base_attributes[base_class.name] = base_class.full_attributes
        else:
            attribute_class.full_attributes = attribute_class.attributes
            attribute_class.base_attributes = {}
        names = Counter(str(attribute.names) for attribute in attribute_class.full_attributes)
        if duplicates := [name for name, count in names.items() if count > 1]:
            raise ValueError(f"Attribute class '{attribute_class.name}' has duplicate attributes {duplicates}")
        by_name[attribute_class.name] = attribute_class
    return dataset


def _pascal_case(name: str) -> str:
    return "".join(word[:1].upper() + word[1:] for word in name.split("_") if word)


@dataclass
class ResolvedAttribute:
    """An attribute of a component in one dataset, with its type resolved for the symmetry of that dataset."""

    name: str
    data_type: str  # C++ type, e.g. "RealValue<sym>"
    description: str
    # language-neutral kind of value: "id" (int32), "int8", "boolean" (int8 0/1), "double",
    # "three_phase" (3 doubles) or "enum" (int8, see enum)
    kind: str
    enum: EnumData | None = None


@dataclass
class ResolvedComponent:
    """A component as it appears in one dataset, e.g. sym_load in input."""

    name: str  # e.g. "sym_load"
    dataset: str  # e.g. "input", "sym_output"
    group: str  # "input", "update" or "output": the datasets that share a namespace in the generated code
    type_name: str  # PascalCase name of the generated type, e.g. "SymLoad", "SymLoadUpdate", "SymLoadOutput"
    class_name: str  # the attribute class of the C++ core, e.g. "LoadGenInput"
    symmetric: bool | None  # None if the attribute class does not depend on the symmetry
    deprecated: bool
    attributes: list[ResolvedAttribute]


@dataclass
class ResolvedDataset:
    name: str  # e.g. "input", "sym_output"
    group: str
    type_name: str  # e.g. "InputDataset", "SymOutputDataset"
    components: list[ResolvedComponent]


# naming of the generated types per dataset: (group, suffix of the component types)
_DATASET_NAMING = {
    "input": ("input", ""),
    "update": ("update", "Update"),
    "sym_output": ("output", "Output"),
    "asym_output": ("output", "AsymOutput"),
    "sc_output": ("output", "ShortCircuitOutput"),
}


# kind of value of the data types that do not depend on the symmetry or the attribute
_FIXED_KINDS = {
    "ID": "id",
    "double": "double",
    "RealValue<symmetric_t>": "double",
    "RealValue<asymmetric_t>": "three_phase",
}


def _attribute_kind(data_type: str, symmetric: bool | None, boolean: bool, enums: dict[str, EnumData]) -> str:
    if data_type in _FIXED_KINDS:
        return _FIXED_KINDS[data_type]
    if data_type == "IntS":
        return "boolean" if boolean else "int8"
    if data_type == "RealValue<sym>":
        if symmetric is None:
            raise ValueError("RealValue<sym> is only allowed in an attribute class that is templated on the symmetry")
        return "double" if symmetric else "three_phase"
    if data_type in enums:
        return "enum"
    raise ValueError(f"Unknown data type '{data_type}': declare it as an enum or map it in model.py")


def _validate_enums(enums: list[EnumData]) -> dict[str, EnumData]:
    by_name: dict[str, EnumData] = {}
    for enum in enums:
        if enum.name in by_name:
            raise ValueError(f"Duplicate enum '{enum.name}'")
        names = Counter(value.name for value in enum.values)
        if duplicates := [name for name, count in names.items() if count > 1]:
            raise ValueError(f"Enum '{enum.name}' has duplicate values {duplicates}")
        for value in enum.values:
            if not -128 <= value.value <= 127:  # noqa: PLR2004
                raise ValueError(f"Value {value.value} of '{enum.name}.{value.name}' does not fit in an IntS")
        by_name[enum.name] = enum
    return by_name


def _resolve_components(
    schema: SchemaModel, all_classes: dict[str, AttributeClass], enums: dict[str, EnumData]
) -> list[ResolvedDataset]:
    datasets = []
    for dataset in schema.dataset_maps.all_datasets:
        for prefix in ["sym_", "asym_"] if dataset.is_template else [""]:
            dataset_name = f"{prefix}{dataset.name}"
            group, suffix = _DATASET_NAMING.get(dataset_name, (dataset_name, _pascal_case(dataset_name)))
            components = []
            for component in dataset.components:
                class_def = all_classes[component.class_name]
                assert class_def.full_attributes is not None  # noqa: S101
                for component_name in component.names:
                    symmetric: bool | None = None
                    if class_def.is_template:
                        # a templated class gets its symmetry from the dataset (sym_output) or the component (sym_load)
                        symmetry_prefix = prefix or next(
                            (p for p in ("sym_", "asym_") if component_name.startswith(p)), None
                        )
                        if symmetry_prefix is None:
                            raise ValueError(
                                f"Component '{component_name}' of the templated class '{class_def.name}' in "
                                f"dataset '{dataset_name}' must start with sym_ or asym_"
                            )
                        symmetric = symmetry_prefix == "sym_"
                    attributes = [
                        ResolvedAttribute(
                            name=str(attribute.names),
                            data_type=attribute.data_type,
                            description=attribute.description,
                            kind=_attribute_kind(attribute.data_type, symmetric, attribute.boolean, enums),
                            enum=enums.get(attribute.data_type),
                        )
                        for attribute in class_def.full_attributes
                    ]
                    for attribute in class_def.full_attributes:
                        if attribute.boolean and attribute.data_type != "IntS":
                            raise ValueError(f"Boolean attribute '{attribute.names}' must be an IntS")
                    components.append(
                        ResolvedComponent(
                            name=component_name,
                            dataset=dataset_name,
                            group=group,
                            type_name=f"{_pascal_case(component_name)}{suffix}",
                            class_name=class_def.name,
                            symmetric=symmetric,
                            deprecated=component.deprecated,
                            attributes=attributes,
                        )
                    )
            datasets.append(
                ResolvedDataset(
                    name=dataset_name,
                    group=group,
                    type_name=f"{_pascal_case(dataset_name)}Dataset",
                    components=components,
                )
            )
    type_names = Counter(f"{dataset.group}.{c.type_name}" for dataset in datasets for c in dataset.components)
    if duplicates := [name for name, count in type_names.items() if count > 1]:
        raise ValueError(f"Several components would generate the same type: {duplicates}")
    return datasets


@dataclass
class ResolvedModel:
    """The validated SchemaModel, together with the template context of every kind of generated file."""

    schema: SchemaModel
    attribute_datasets: list[DatasetMetaData]
    dataset_class_maps: dict[str, Any]
    error_codes: dict[str, Any]
    enums: list[EnumData]
    datasets: list[ResolvedDataset]

    def contexts(self, kind: str) -> list[tuple[str, dict[str, Any]]]:
        """Return (name, template context) for every file of the given kind that has to be generated."""
        contexts = {
            "attribute_classes": lambda: [
                (dataset.name, {"classes": dataset.classes, "name": dataset.name})
                for dataset in self.attribute_datasets
            ],
            "dataset_class_maps": lambda: [(self.schema.dataset_maps_name, self.dataset_class_maps)],
            "error_codes": lambda: [(self.schema.error_codes_name, self.error_codes)],
            "enums": lambda: [(enum.name, {"enum": enum, "na_value": NA_INT_S}) for enum in self.enums],
            "components": lambda: [
                (f"{component.group}/{component.type_name}", {"component": component, "na_value": NA_INT_S})
                for dataset in self.datasets
                for component in dataset.components
            ],
            "datasets": lambda: [
                (f"{dataset.group}/{dataset.type_name}", {"dataset": dataset}) for dataset in self.datasets
            ],
            "model": lambda: [("model", {"enums": self.enums, "datasets": self.datasets, "na_value": NA_INT_S})],
        }
        if kind not in contexts:
            raise ValueError(f"Unknown kind of generated file: {kind}")
        return contexts[kind]()


def _dataset_class_maps_context(schema: SchemaModel, all_classes: dict[str, AttributeClass]) -> dict[str, Any]:
    all_map: dict[str, dict[str, list[str]]] = {}
    deprecated_map: dict[str, list[str]] = {}
    all_attributes: set[str] = set()
    for dataset in schema.dataset_maps.all_datasets:
        prefixes = ["sym_", "asym_"] if dataset.is_template else [""]
        for prefix in prefixes:
            all_components = {}
            deprecated_components = []
            for component in dataset.components:
                class_def = all_classes.get(component.class_name)
                if class_def is None:
                    raise ValueError(f"Dataset '{dataset.name}' refers to unknown class '{component.class_name}'")
                assert class_def.full_attributes is not None  # noqa: S101
                component_attributes = [str(attribute.names) for attribute in class_def.full_attributes]
                all_attributes.update(component_attributes)
                for component_name in component.names:
                    all_components[component_name] = component_attributes
                    if component.deprecated:
                        deprecated_components.append(component_name)
            all_map[f"{prefix}{dataset.name}"] = all_components
            deprecated_map[f"{prefix}{dataset.name}"] = deprecated_components
    return {"all_map": all_map, "deprecated_map": deprecated_map, "all_attributes": sorted(all_attributes)}


def _error_codes_context(schema: SchemaModel) -> dict[str, Any]:
    error_code_data = schema.error_codes
    error_codes = error_code_data.error_codes
    error_code_categories = _categorize_error_codes(
        error_codes, error_code_data.error_code_level_n_bits, error_code_data.error_code_max_bits
    )
    _validate_exception_mappings(error_code_data.exception_mappings, error_codes)
    user_types = sorted(
        {error_code.user_type for error_code in error_codes if error_code.user_type},
        key=str.lower,
    )
    # a user type shared by several error codes (e.g. PowerGridError) cannot identify a single code
    user_type_counts = Counter(error_code.user_type for error_code in error_codes)
    named_error_codes = [
        error_code
        for error_code in error_codes
        if error_code.user_type and error_code.public and user_type_counts[error_code.user_type] == 1
    ]
    return {
        "error_code_level_n_bits": error_code_data.error_code_level_n_bits,
        "error_code_max_bits": error_code_data.error_code_max_bits,
        "error_code_categories": error_code_categories,
        "error_codes": error_codes,
        "api_error_codes": _resolve_api_error_codes(error_codes),
        "named_error_codes": named_error_codes,
        "exception_mappings": error_code_data.exception_mappings,
        "user_types": user_types,
    }


def resolve(schema: SchemaModel) -> ResolvedModel:
    """Validate the schema and derive everything that the templates need."""
    attribute_datasets = [_resolve_attribute_classes(dataset) for dataset in schema.attribute_datasets]
    # class names are unique across datasets, so dataset maps can refer to them without naming the dataset
    all_classes: dict[str, AttributeClass] = {}
    for dataset in attribute_datasets:
        for attribute_class in dataset.classes:
            if attribute_class.name in all_classes:
                raise ValueError(f"Attribute class '{attribute_class.name}' is declared in several datasets")
            all_classes[attribute_class.name] = attribute_class
    enums = _validate_enums(schema.enums)
    return ResolvedModel(
        schema=schema,
        attribute_datasets=attribute_datasets,
        dataset_class_maps=_dataset_class_maps_context(schema, all_classes),
        error_codes=_error_codes_context(schema),
        enums=list(enums.values()),
        datasets=_resolve_components(schema, all_classes, enums),
    )
