import os
import tempfile
from pathlib import Path

import uvicorn

from backend.app.main import create_app


if __name__ == "__main__":
    os.environ.pop("APP_ACCESS_TOKEN", None)
    with tempfile.TemporaryDirectory(prefix="yantai-browser-test-") as directory:
        uvicorn.run(create_app(Path(directory)), host="127.0.0.1", port=8765, log_level="warning")
