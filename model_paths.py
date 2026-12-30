"""Locate local model weights without relying on sibling repositories."""

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
config = ROOT / "studio.local.json"
settings = json.loads(config.read_text(encoding="utf-8-sig")) if config.exists() else {}
MODELS = ROOT / os.getenv("KARAOKE_MODELS", settings.get("models", "models"))
