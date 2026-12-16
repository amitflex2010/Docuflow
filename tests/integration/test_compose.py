from pathlib import Path

import pytesseract
import yaml

SERVICES = yaml.safe_load(Path("/srv/docker-compose.yml").read_text())["services"]


def mounts(name):
    return SERVICES[name].get("volumes", [])


def test_long_running_services_cannot_read_env_file():
    for name in ("api", "migrate", "worker"):
        if name in SERVICES:
            sources = [m.split(":")[0].rstrip("/") for m in mounts(name)]
            assert "." not in sources, f"{name} mounts the whole repository, including .env"
    assert "/dev/null:/srv/.env:ro" in mounts("test")


def test_tesseract_is_installed():
    assert pytesseract.get_tesseract_version().major >= 5
