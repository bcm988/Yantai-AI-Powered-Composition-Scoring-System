import json
import os
import zipfile
from pathlib import Path


root = Path(__file__).resolve().parents[1]
source = root / ".build" / "desktop-release" / "Yantai"
version = json.loads((root / "frontend" / "package.json").read_text(encoding="utf-8"))["version"]
destination = root / "release" / f"Yantai-{version}-Windows-x64-Portable.zip"
destination.parent.mkdir(parents=True, exist_ok=True)
temporary = destination.with_suffix(".tmp")
runtime = source / "_internal"
if not runtime.is_dir():
    raise FileNotFoundError(runtime)
with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
    for name in ("Yantai.exe", "Yantai.exe.config"):
        archive.write(source / name, name)
    for path in sorted(runtime.rglob("*")):
        if path.is_file():
            archive.write(path, path.relative_to(source))
    archive.write(root / "docs" / "desktop-guide.md", "desktop-guide.md")
os.replace(temporary, destination)
print(f"Portable package: {destination.name}")
