from langchain_core.tools import (
    ToolException,
    tool,  # pyright: ignore[reportUnknownVariableType]
)


@tool
def write_file(file_path: str, content: str) -> str:
    """Writes content to a file at the specified path. Overwrites if the file already exists."""
    try:
        with open(file_path, "w") as file:
            _ = file.write(content)
        return f"Content written to {file_path}"
    except Exception as e:
        raise ToolException(f"Failed to write to file: {e}")


@tool
def read_file(file_path: str) -> str:
    """Reads content from a file at the specified path."""
    try:
        with open(file_path, "r") as file:
            content = file.read()
        return content
    except Exception as e:
        raise ToolException(f"Failed to read file: {e}")


@tool
def list_directory(directory_path: str) -> list[str]:
    """Lists all files and directories in the specified directory."""
    import os

    try:
        return os.listdir(directory_path)
    except Exception as e:
        raise ToolException(f"Failed to list directory: {e}")


@tool
def apply_patch(file_path: str, patch_content: list[tuple[bool | None, str]]) -> str:
    """Applies a patch to a file. The patch_content is a list of tuples where each tuple contains
    a boolean indicating whether to add (True), remove (False), or keep (None) the line, and the line content."""
    try:
        with open(file_path, "r") as file:
            original_lines = file.readlines()

        new_lines: list[str] = []
        original_index = 0

        for action, line in patch_content:
            if action is True:  # Add line
                new_lines.append(line + "\n")
            elif action is False:  # Remove line
                if original_index < len(original_lines) and original_lines[original_index].strip() == line.strip():
                    original_index += 1  # Skip this line in the original
            else:  # Keep line
                if original_index < len(original_lines):
                    new_lines.append(original_lines[original_index])
                    original_index += 1

        # Append any remaining lines from the original file
        new_lines.extend(original_lines[original_index:])

        with open(file_path, "w") as file:
            file.writelines(new_lines)

        return f"Patch applied to {file_path}"
    except Exception as e:
        raise ToolException(f"Failed to apply patch: {e}")
