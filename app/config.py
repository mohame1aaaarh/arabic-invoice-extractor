"""Every knob comes from the environment. Nothing about a host is hardcoded."""
import os

class Settings:
    provider: str = os.environ.get("EXTRACT_PROVIDER", "gemini:gemini-flash-lite-latest")
    mode: str = os.environ.get("EXTRACT_CONFIG", "vlm")
    review_threshold: float = float(os.environ.get("REVIEW_THRESHOLD", "0.75"))
    storage_dir: str = os.environ.get("STORAGE_DIR", "/tmp/invoice-service")
    max_upload_mb: int = int(os.environ.get("MAX_UPLOAD_MB", "15"))
    webhook_timeout: int = int(os.environ.get("WEBHOOK_TIMEOUT_S", "20"))
    workers: int = int(os.environ.get("JOB_WORKERS", "2"))
    batch_workers: int = int(os.environ.get("BATCH_WORKERS", "3"))
    api_version: str = "1.0"

settings = Settings()
