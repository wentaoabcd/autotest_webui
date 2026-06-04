import os

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
BASE_DIR = os.path.abspath(os.getenv("SCRIPT_DIR", os.path.join(ROOT_DIR, "scripts")))
LOG_DIR = os.path.abspath(os.getenv("LOG_DIR", os.path.join(ROOT_DIR, "logs")))
CONFIG_DIR = os.path.abspath(os.getenv("CONFIG_DIR", os.path.join(ROOT_DIR, "configs")))
REPORTS_DIR = os.path.abspath(os.getenv("REPORTS_DIR", os.path.join(ROOT_DIR, "reports")))

for d in (BASE_DIR, LOG_DIR, CONFIG_DIR, REPORTS_DIR):
    os.makedirs(d, exist_ok=True)
