# SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>
#
# SPDX-License-Identifier: MPL-2.0

"""Tool-agnostic intermediate representation (IR) of the code generation.

Every frontend (see frontends/) reads its own schema language and produces a SchemaModel.
Everything downstream (validation, derived data, templates) only depends on these classes,
so a schema language can be swapped without touching any template.
"""

from dataclasses import dataclass, field

from dataclasses_json import DataClassJsonMixin


@dataclass
class Attribute(DataClassJsonMixin):
    data_type: str  # C++ spelling of the type in the PGM core, e.g. "double", "ID", "RealValue<sym>"
    names: str | list[str]  # a list is a shorthand for several attributes with the same type and description
    description: str
    boolean: bool = False  # an IntS that holds 0 or 1, e.g. a status; generated as a boolean where a language has one
    nan_value: str | None = None  # derived by the model, frontends leave it empty


@dataclass
class AttributeClass(DataClassJsonMixin):
    name: str
    attributes: list[Attribute]  # own attributes only, i.e. without the ones of the base class
    base: str | None = None
    is_template: bool = False  # templated on the symmetry (symmetric_t / asymmetric_t)
    # derived by the model, frontends leave these empty
    full_attributes: list[Attribute] | None = None
    full_name: str | None = None
    specification_names: list[str] | None = None
    base_attributes: dict[str, list[Attribute]] | None = None


@dataclass
class DatasetMetaData(DataClassJsonMixin):
    name: str  # e.g. "input"; also the name of the generated files, e.g. input.hpp
    classes: list[AttributeClass]


@dataclass
class ObjectMapData(DataClassJsonMixin):
    names: list[str]  # component names, e.g. ["sym_load", "asym_load"]
    class_name: str
    deprecated: bool = False  # TODO(mgovers): v2: remove deprecated components from the data instead


@dataclass
class DatasetMapData(DataClassJsonMixin):
    name: str
    is_template: bool  # exists as a sym_ and asym_ variant
    components: list[ObjectMapData]


@dataclass
class AllDatasetMapData(DataClassJsonMixin):
    all_datasets: list[DatasetMapData]


@dataclass
class ErrorCodeData(DataClassJsonMixin):
    name: str
    index: int
    value: str  # hexadecimal literal, e.g. "0x00000105"
    description: str
    base_type: str | None = None
    user_type: str | None = None
    status: str | None = None
    public: bool = True  # if False, the C++ API exposes the error as its nearest public base type


@dataclass
class ExceptionMappingData(DataClassJsonMixin):
    exception: str
    error_code: str


@dataclass
class ErrorCodeMetaData(DataClassJsonMixin):
    error_code_level_n_bits: int
    error_code_max_bits: int
    error_codes: list[ErrorCodeData]
    exception_mappings: list[ExceptionMappingData]


@dataclass
class EnumValueData(DataClassJsonMixin):
    name: str  # as in the public (Python) API, e.g. "const_power"
    value: int  # the value in the C++ core; -128 (na_IntS) is the "not available" value
    description: str | None = None
    deprecated: str | None = None  # deprecation message


@dataclass
class EnumData(DataClassJsonMixin):
    """An enumeration of the PGM core that is the data type of attributes, e.g. LoadGenType (stored as IntS)."""

    name: str  # the C++ type name, which attributes use as their data_type
    description: str
    values: list[EnumValueData]


@dataclass
class AllEnumData(DataClassJsonMixin):
    enums: list[EnumData]


@dataclass
class SchemaModel:
    """Everything the generated code is rendered from, as produced by a frontend.

    The order of all lists is significant: it is the order in which the generated code lists them.
    """

    attribute_datasets: list[DatasetMetaData]  # one generated attribute_classes file per entry
    dataset_maps: AllDatasetMapData
    error_codes: ErrorCodeMetaData
    enums: list[EnumData] = field(default_factory=list)
    # names of the generated files, e.g. dataset_definitions.h and error_codes.h
    dataset_maps_name: str = "dataset_definitions"
    error_codes_name: str = "error_codes"
    source_files: list[str] = field(default_factory=list)  # for diagnostics only
