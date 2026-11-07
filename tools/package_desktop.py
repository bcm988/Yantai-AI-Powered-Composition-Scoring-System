import os
import zipfile
from pathlib import Path


root = Path(__file__).resolve().parents[1]
source = root / ".build" / "desktop" / "Yantai"
destination = root / "release" / "Yantai-V1.0-Windows-x64.zip"
destination.parent.mkdir(parents=True, exist_ok=True)
temporary = destination.with_suffix(".tmp")
with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
    for path in sorted(source.rglob("*")):
        if path.is_file():
            archive.write(path, path.relative_to(source))
    archive.write(root / "docs" / "desktop-guide.md", "desktop-guide.md")
os.replace(temporary, destination)
print(f"Portable package: {destination.name}")
