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
    ErrorCodeData,
    ExceptionMappingData,
    SchemaModel,
)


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


@dataclass
class ResolvedModel:
    """The validated SchemaModel, together with the template context of every kind of generated file."""

    schema: SchemaModel
    attribute_datasets: list[DatasetMetaData]
    dataset_class_maps: dict[str, Any]
    error_codes: dict[str, Any]

    def contexts(self, kind: str) -> list[tuple[str, dict[str, Any]]]:
        """Return (name, template context) for every file of the given kind that has to be generated."""
        if kind == "attribute_classes":
            return [
                (dataset.name, {"classes": dataset.classes, "name": dataset.name})
                for dataset in self.attribute_datasets
            ]
        if kind == "dataset_class_maps":
            return [(self.schema.dataset_maps_name, self.dataset_class_maps)]
        if kind == "error_codes":
            return [(self.schema.error_codes_name, self.error_codes)]
        raise ValueError(f"Unknown kind of generated file: {kind}")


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
    return ResolvedModel(
        schema=schema,
        attribute_datasets=attribute_datasets,
        dataset_class_maps=_dataset_class_maps_context(schema, all_classes),
        error_codes=_error_codes_context(schema),
    )
