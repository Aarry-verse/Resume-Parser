
from pathlib import Path

# Project root
BASE_DIR = Path(__file__).resolve().parent.parent

# Persistent directories within the app filesystem
DATA_DIR = BASE_DIR / "data"
STORAGE_DIR = BASE_DIR / "resume_storage"
BACKUP_DIR = DATA_DIR / "backups"

# Create directories if missing
DATA_DIR.mkdir(parents=True, exist_ok=True)
STORAGE_DIR.mkdir(parents=True, exist_ok=True)
BACKUP_DIR.mkdir(parents=True, exist_ok=True)

# SQLite database
DATABASE_PATH = DATA_DIR / "screening.db"
