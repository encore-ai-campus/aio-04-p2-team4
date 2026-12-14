"""Load non-versioned project-root settings; process environment wins."""
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]

def load_environment(path=None):
    return load_dotenv(path or PROJECT_ROOT/'.env', override=False, encoding='utf-8-sig', interpolate=False)
