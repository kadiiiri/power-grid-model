# SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>
#
# SPDX-License-Identifier: MPL-2.0

"""Frontend for the hand-written JSON files in data/: the IR serialized as JSON."""

from pathlib import Path

from frontends import Frontend
from meta_data import AllDatasetMapData, AllEnumData, DatasetMetaData, ErrorCodeMetaData, SchemaModel

DATA_DIR = Path(__file__).parents[1] / "data"


def _single_file(directory: Path) -> Path:
    files = sorted(directory.glob("*.json"))
    if len(files) != 1:
        raise ValueError(f"Expected exactly one JSON file in {directory}, found {[file.name for file in files]}")
    return files[0]


def load() -> SchemaModel:
    # the order of the attribute datasets does not matter for the output; sort it to be deterministic
    attribute_files = sorted((DATA_DIR / "attribute_classes").glob("*.json"))
    dataset_maps_file = _single_file(DATA_DIR / "dataset_class_maps")
    error_codes_file = _single_file(DATA_DIR / "error_codes")
    enums_file = _single_file(DATA_DIR / "enums")
    return SchemaModel(
        attribute_datasets=[DatasetMetaData.schema().loads(file.read_text()) for file in attribute_files],
        dataset_maps=AllDatasetMapData.schema().loads(dataset_maps_file.read_text()),
        error_codes=ErrorCodeMetaData.schema().loads(error_codes_file.read_text()),
        enums=AllEnumData.schema().loads(enums_file.read_text()).enums,
        dataset_maps_name=dataset_maps_file.stem,
        error_codes_name=error_codes_file.stem,
        source_files=[str(file) for file in [*attribute_files, dataset_maps_file, error_codes_file, enums_file]],
    )


FRONTEND = Frontend(name="json", description="JSON data files in code_generation/data (the IR as JSON)", load=load)
