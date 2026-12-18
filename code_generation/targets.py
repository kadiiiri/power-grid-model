# SPDX-FileCopyrightText: Contributors to the Power Grid Model project <powergridmodel@lfenergy.org>
#
# SPDX-License-Identifier: MPL-2.0

"""Registry of the languages (targets) that code can be generated for, and the templates of each.

The C, C++ and Python targets generate files that are part of this repository; they are the default.
The other targets show how the same model is rendered for other languages; they are generated on request.
"""

from dataclasses import dataclass
from pathlib import Path

KINDS = ("attribute_classes", "dataset_class_maps", "error_codes", "enums", "components", "datasets", "model")

TEMPLATE_DIR = Path(__file__).parent / "templates"
REPO_ROOT = Path(__file__).parents[1]
EXTRA_OUTPUT_ROOT = Path(__file__).parent / "build"  # ignored by git


@dataclass(frozen=True)
class Template:
    kind: str  # one of KINDS: which part of the model the template is rendered with
    template: str  # relative to TEMPLATE_DIR
    # relative to the output root of the target; {name} is the name of the rendered data, e.g. "input".
    # By default the output mirrors the template path, with the kind replaced by {name}.
    output: str | None = None

    def output_path(self, name: str) -> str:
        if self.output is not None:
            return self.output.format(name=name)
        directory, _, file_name = self.template.removesuffix(".jinja").rpartition("/")
        file_name = file_name.replace(self.kind, name, 1)
        return f"{directory}/{file_name}" if directory else file_name


@dataclass(frozen=True)
class Target:
    name: str
    description: str
    templates: tuple[Template, ...]
    default_output_root: Path
    default: bool  # part of a plain `code_gen.py` run


_C_API = "power_grid_model_c/power_grid_model_c"
_CORE = "power_grid_model_c/power_grid_model/include/power_grid_model"
_CPP_API = "power_grid_model_c/power_grid_model_cpp/include/power_grid_model_cpp"
_JAVA_SOURCES = "src/main/java/org/lfenergy/pgm"
_KOTLIN_SOURCES = "src/main/kotlin/org/lfenergy/pgm"

TARGETS: dict[str, Target] = {
    target.name: target
    for target in (
        Target(
            name="c",
            description="C API: error codes and dataset definitions",
            templates=(
                Template("error_codes", f"{_C_API}/include/power_grid_model_c/error_codes.h.jinja"),
                Template("dataset_class_maps", f"{_C_API}/include/power_grid_model_c/dataset_class_maps.h.jinja"),
                Template("dataset_class_maps", f"{_C_API}/src/dataset_class_maps.cpp.jinja"),
            ),
            default_output_root=REPO_ROOT,
            default=True,
        ),
        Target(
            name="cpp",
            description="C++ core, C++ API and C++ tests",
            templates=(
                Template("attribute_classes", f"{_CORE}/auxiliary/attribute_classes.hpp.jinja"),
                Template("attribute_classes", f"{_CORE}/auxiliary/meta_gen/attribute_classes.hpp.jinja"),
                Template("attribute_classes", f"{_CORE}/auxiliary/static_asserts/attribute_classes.hpp.jinja"),
                Template("error_codes", f"{_CORE}/common/error_codes.hpp.jinja"),
                Template("error_codes", f"{_CORE}/common/static_asserts/error_codes.hpp.jinja"),
                Template("error_codes", f"{_CPP_API}/error_codes.hpp.jinja"),
                Template("error_codes", "tests/cpp_validation_tests/validation_error_codes.hpp.jinja"),
                Template("error_codes", "tests/native_api_tests/test_api_error_codes.cpp.jinja"),
            ),
            default_output_root=REPO_ROOT,
            default=True,
        ),
        Target(
            name="python",
            description="Python package and Python tests",
            templates=(
                Template("dataset_class_maps", "src/power_grid_model/_core/dataset_class_maps.py.jinja"),
                Template("error_codes", "src/power_grid_model/_core/error_codes.py.jinja"),
                Template("error_codes", "tests/unit/validation_error_codes.py.jinja"),
            ),
            default_output_root=REPO_ROOT,
            default=True,
        ),
        Target(
            name="java",
            description="Java: data model (input, update, output records, enums), error codes and exceptions",
            templates=(
                Template("error_codes", "java/ErrorCode.java.jinja", f"{_JAVA_SOURCES}/ErrorCode.java"),
                Template("error_codes", "java/PowerGridErrors.java.jinja", f"{_JAVA_SOURCES}/PowerGridErrors.java"),
                Template("dataset_class_maps", "java/DatasetType.java.jinja", f"{_JAVA_SOURCES}/DatasetType.java"),
                Template("dataset_class_maps", "java/ComponentType.java.jinja", f"{_JAVA_SOURCES}/ComponentType.java"),
                Template("dataset_class_maps", "java/AttributeType.java.jinja", f"{_JAVA_SOURCES}/AttributeType.java"),
                # the data model: a record per component and dataset, the enums of the attributes, dataset containers
                Template("enums", "java/model/Enum.java.jinja", f"{_JAVA_SOURCES}/{{name}}.java"),
                Template("model", "java/model/ThreePhase.java.jinja", f"{_JAVA_SOURCES}/ThreePhase.java"),
                Template("components", "java/model/Component.java.jinja", f"{_JAVA_SOURCES}/{{name}}.java"),
                Template("datasets", "java/model/Dataset.java.jinja", f"{_JAVA_SOURCES}/{{name}}.java"),
            ),
            default_output_root=EXTRA_OUTPUT_ROOT / "java",
            default=False,
        ),
        Target(
            name="kotlin",
            description="Kotlin: error codes, exception hierarchy and dataset definitions",
            templates=(
                Template("error_codes", "kotlin/ErrorCodes.kt.jinja", f"{_KOTLIN_SOURCES}/ErrorCodes.kt"),
                Template(
                    "dataset_class_maps",
                    "kotlin/DatasetDefinitions.kt.jinja",
                    f"{_KOTLIN_SOURCES}/DatasetDefinitions.kt",
                ),
            ),
            default_output_root=EXTRA_OUTPUT_ROOT / "kotlin",
            default=False,
        ),
        Target(
            name="rust",
            description="Rust: error codes and dataset definitions",
            templates=(
                Template("error_codes", "rust/error_codes.rs.jinja", "src/{name}.rs"),
                Template("dataset_class_maps", "rust/dataset_class_maps.rs.jinja", "src/{name}.rs"),
            ),
            default_output_root=EXTRA_OUTPUT_ROOT / "rust",
            default=False,
        ),
    )
}

DEFAULT_TARGETS = [name for name, target in TARGETS.items() if target.default]
