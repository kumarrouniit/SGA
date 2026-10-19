import os
import secrets
import stat
from pathlib import Path


def write_files_under_approved_root(
    output_dir: Path,
    *,
    approved_root: Path | None,
    rendered_files: dict[str, str],
) -> dict[str, Path]:
    if approved_root is None:
        raise ValueError("An explicitly configured report output root is required")
    if any(not name or Path(name).name != name for name in rendered_files):
        raise ValueError("Report filenames must be fixed base names")
    root = approved_root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("The configured report output root must be a directory")
    relative_output = _validated_relative_output(root, output_dir)
    root_fd = _open_directory_chain(root)
    try:
        output_fd = _open_output_directory(root_fd, relative_output)
        try:
            for name, content in rendered_files.items():
                _write_report_file(output_fd, name, content.encode("utf-8"))
        finally:
            os.close(output_fd)
    finally:
        os.close(root_fd)
    destination = root.joinpath(*relative_output)
    return {name: destination / name for name in rendered_files}


def _validated_relative_output(root: Path, output_dir: Path) -> tuple[str, ...]:
    if ".." in output_dir.parts:
        raise ValueError("Report output path cannot contain parent traversal")
    if output_dir.is_absolute():
        try:
            relative = output_dir.relative_to(root)
        except ValueError as exc:
            raise ValueError(
                "Report output path must be within the configured report root"
            ) from exc
    else:
        relative = output_dir
    if any(part in {"", ".", ".."} for part in relative.parts):
        raise ValueError("Report output path contains an unsafe component")
    return relative.parts


def _open_directory_chain(path: Path) -> int:
    if not hasattr(os, "O_NOFOLLOW"):
        raise RuntimeError("Safe report writing requires O_NOFOLLOW support")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open(path.anchor, flags)
    try:
        for component in path.parts[1:]:
            next_descriptor = os.open(component, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = next_descriptor
        if not stat.S_ISDIR(os.fstat(descriptor).st_mode):
            raise ValueError("The configured report output root is not a directory")
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def _open_output_directory(root_fd: int, components: tuple[str, ...]) -> int:
    descriptor = os.dup(root_fd)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        for component in components:
            try:
                os.mkdir(component, mode=0o700, dir_fd=descriptor)
            except FileExistsError:
                pass
            next_descriptor = os.open(component, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = next_descriptor
        if not stat.S_ISDIR(os.fstat(descriptor).st_mode):
            raise ValueError("Report output destination is not a directory")
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def _write_report_file(directory_fd: int, name: str, content: bytes) -> None:
    temporary_name = f".{name}.{secrets.token_hex(16)}.tmp"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    descriptor = os.open(temporary_name, flags, 0o600, dir_fd=directory_fd)
    try:
        offset = 0
        while offset < len(content):
            written = os.write(descriptor, content[offset:])
            if written <= 0:
                raise OSError("Report file write made no forward progress")
            offset += written
        os.fsync(descriptor)
    except BaseException:
        os.close(descriptor)
        try:
            os.unlink(temporary_name, dir_fd=directory_fd)
        except FileNotFoundError:
            pass
        raise
    else:
        os.close(descriptor)
    try:
        os.replace(
            temporary_name,
            name,
            src_dir_fd=directory_fd,
            dst_dir_fd=directory_fd,
        )
    except BaseException:
        try:
            os.unlink(temporary_name, dir_fd=directory_fd)
        except FileNotFoundError:
            pass
        raise
