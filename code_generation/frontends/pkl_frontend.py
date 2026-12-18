# SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>
#
# SPDX-License-Identifier: MPL-2.0

"""Frontend for the Pkl schema in schema/ (https://pkl-lang.org).

The schema is evaluated with the pkl CLI: schema/export.pkl renders it as JSON in the shape of the SchemaModel.
Pkl's own code generators (pkl-codegen-java, pkl-codegen-kotlin) are available as native generators.
"""

import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

from frontends import Frontend
from meta_data import AllDatasetMapData, DatasetMetaData, EnumData, ErrorCodeMetaData, SchemaModel

SCHEMA_DIR = Path(__file__).parents[1] / "schema"
EXPORT_MODULE = SCHEMA_DIR / "export.pkl"
# the modules of the data model, for the native generators: the attribute types (enums, ThreePhase), the attribute
# classes and the dataset classes. Not Annotations.pkl (annotations only exist inside Pkl), nor the modules that only
# describe the schema data (DatasetDefinitions.pkl, ErrorCodes.pkl).
NATIVE_MODULES = (
    "AttributeClasses.pkl",
    "Input.pkl",
    "Output.pkl",
    "Update.pkl",
    "Datasets.pkl",
)
NATIVE_PACKAGE = "org.lfenergy.pgm.model"
# options of the native generators: Javadoc from the doc comments, the classes in a package (the modules have no
# package of their own: rename the empty prefix), constructor parameters without pkl-config-java's @Named, so that
# the generated code needs only the jspecify annotations
NATIVE_OPTIONS = {
    "java": ("--generate-javadoc", f"--rename=={NATIVE_PACKAGE}.", "--params-annotation=none"),
    "kotlin": ("--generate-kdoc", f"--rename=={NATIVE_PACKAGE}."),
}
PKL_RELEASES = "https://github.com/apple/pkl/releases"
# language: (environment variable, executable)
NATIVE_GENERATORS = {
    "java": ("PKL_CODEGEN_JAVA", "pkl-codegen-java"),
    "kotlin": ("PKL_CODEGEN_KOTLIN", "pkl-codegen-kotlin"),
}


def _find_executable(env_var: str, name: str) -> str:
    """Return the executable named by the environment variable, else the one on the PATH."""
    executable = os.environ.get(env_var) or shutil.which(name)
    if not executable:
        raise FileNotFoundError(
            f"'{name}' not found: put it on the PATH or set {env_var} to its location. Download it from {PKL_RELEASES}"
        )
    return executable


def _run(command: list[str]) -> str:
    result = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
    if result.returncode != 0:
        raise RuntimeError(f"Command failed: {' '.join(command)}\n{result.stderr}")
    return result.stdout


def load() -> SchemaModel:
    data = json.loads(_run([_find_executable("PKL", "pkl"), "eval", "--format", "json", str(EXPORT_MODULE)]))
    return SchemaModel(
        attribute_datasets=[DatasetMetaData.from_dict(dataset) for dataset in data["attribute_datasets"]],
        dataset_maps=AllDatasetMapData.from_dict(data["dataset_maps"]),
        error_codes=ErrorCodeMetaData.from_dict(data["error_codes"]),
        enums=[EnumData.from_dict(enum) for enum in data["enums"]],
        dataset_maps_name=data["dataset_maps_name"],
        error_codes_name=data["error_codes_name"],
        source_files=[str(file) for file in sorted(SCHEMA_DIR.glob("*.pkl"))],
    )


def _jar_command(executable: str) -> list[str]:
    # the released pkl-codegen-* files are executable jars: a shell/batch preamble in front of a jar, without shebang
    if zipfile.is_zipfile(executable):
        return [_find_executable("JAVA", "java"), "-jar", executable]
    return [executable]


def generate_native(languages: list[str], out_dir: Path) -> None:
    """Generate Java/Kotlin classes for the schema types with Pkl's own code generators."""
    for language in languages:
        env_var, name = NATIVE_GENERATORS[language]
        output_dir = out_dir / language
        print(f"Generating native {language} code: {output_dir}")
        _run(
            [
                *_jar_command(_find_executable(env_var, name)),
                "--output-dir",
                str(output_dir),
                *NATIVE_OPTIONS[language],
                *(str(SCHEMA_DIR / module) for module in NATIVE_MODULES),
            ]
        )


FRONTEND = Frontend(
    name="pkl",
    description="Pkl schema in code_generation/schema (needs the pkl CLI)",
    load=load,
    native_languages=tuple(NATIVE_GENERATORS),
    generate_native=generate_native,
)
