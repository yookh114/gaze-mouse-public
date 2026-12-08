"""Static inspection of a newly built helper; never loads/executes it or requests UAC.

The reviewed onedir bootloader resolves its contents from its executable directory,
not inherited _PYI_APPLICATION_HOME_DIR. This check is not an installed-ACL,
signature, owner-death recovery, or runtime privacy attestation.
"""

from importlib.metadata import version
from pathlib import Path
from xml.etree import ElementTree

REVIEWED_PYINSTALLER = "6.22.3"
HELPER_EXCLUDED_MODULES = (
    "PySide6",
    "shiboken6",
    "httpx",
    "keyring",
    "uiautomation",
    "cv2",
    "mediapipe",
    "matplotlib",
    "PIL",
    "sounddevice",
)


def require_reviewed_toolchain():
    if version("pyinstaller") != REVIEWED_PYINSTALLER:
        raise ValueError("Protection helper needs the reviewed PyInstaller 6.22.3 toolchain")


def inspect_helper(directory: Path) -> dict:
    import pefile
    from PyInstaller.archive.readers import CArchiveReader

    require_reviewed_toolchain()
    executable = directory / "GazeMouse-Protection.exe"
    python = directory / "_protection/python314.dll"
    for path in (executable, python):
        if not path.is_file() or any(
            parent.is_symlink() or parent.is_junction() for parent in (path, *path.parents)
        ):
            raise ValueError("Protection helper must have unlinked onedir runtime files")
    archive = CArchiveReader(str(executable))
    if archive.options != ["pyi-contents-directory _protection"]:
        raise ValueError("Unexpected helper interpreter or contents-directory options")
    if (
        not archive.toc
        or any(entry[-1] not in {"m", "M", "s", "z"} for entry in archive.toc.values())
        or archive.toc.get("protection_launch", (None,))[-1] != "s"
    ):
        raise ValueError(
            "Protection helper must be onedir without extraction, splash or multipackage"
        )
    scripts = {name for name, entry in archive.toc.items() if entry[-1] == "s"}
    if not scripts <= {
        "pyiboot01_bootstrap",
        "pyi_rth_inspect",
        "pyi_rth_pkgutil",
        "pyi_rth_multiprocessing",
        "protection_launch",
    }:
        raise ValueError("Unreviewed protection helper startup hook")
    if [name for name, entry in archive.toc.items() if entry[-1] == "z"] != ["PYZ.pyz"]:
        raise ValueError("Unexpected protection helper Python archive")
    modules = archive.open_embedded_archive("PYZ.pyz").toc
    if any(
        name == excluded or name.startswith(excluded + ".")
        for name in modules
        for excluded in HELPER_EXCLUDED_MODULES
    ):
        raise ValueError(
            "Camera, inference, GUI or Jev modules must not run in the privileged helper"
        )
    binary = pefile.PE(str(executable), fast_load=True)
    try:
        if (
            binary.FILE_HEADER.Machine != 0x8664
            or binary.FILE_HEADER.Characteristics & 0x2000
            or binary.OPTIONAL_HEADER.Subsystem != 2
        ):
            raise ValueError("Protection helper must be a Windows x64 windowed executable")
        binary.parse_data_directories(directories=[2])
        resources = binary.DIRECTORY_ENTRY_RESOURCE.entries
        manifests = [entry for entry in resources if entry.id == 24]
        if len(manifests) != 1 or len(manifests[0].directory.entries) != 1:
            raise ValueError("Protection helper needs exactly one embedded manifest")
        manifest = manifests[0].directory.entries[0]
        if manifest.id != 1 or len(manifest.directory.entries) != 1:
            raise ValueError("Unexpected protection helper manifest layout")
        resource = manifest.directory.entries[0].data.struct
        if not 0 < resource.Size <= 65536:
            raise ValueError("Invalid protection helper manifest size")
        data = binary.get_data(resource.OffsetToData, resource.Size)
        if len(data) != resource.Size:
            raise ValueError("Incomplete protection helper manifest")
        levels = ElementTree.fromstring(data).findall(
            ".//{urn:schemas-microsoft-com:asm.v3}requestedExecutionLevel"
        )
        if len(levels) != 1 or levels[0].attrib != {
            "level": "requireAdministrator",
            "uiAccess": "false",
        }:
            raise ValueError(
                "Only the dedicated helper may request requireAdministrator without uiAccess"
            )
    finally:
        binary.close()
    return {
        "check_kind": "protection-helper-static-inspection",
        "reviewed_pyinstaller_version": REVIEWED_PYINSTALLER,
        "onedir_verified": True,
        "contents_directory": "_protection",
        "x64_windowed_verified": True,
        "administrator_manifest_verified": True,
        "privileged_import_boundary_verified": True,
        "helper_executed": False,
        "uac_requested": False,
        "installed_acl_verified": False,
        "network_privacy_verified": False,
    }
