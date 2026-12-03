"""Application configuration."""

from pathlib import Path

from pydantic import BaseModel, Field


class LocalConfig(BaseModel):
    cache_dir: Path = Path.home() / ".cache" / "autohijdra"
    cache_ceiling_bytes: int = Field(default=10 * 1024**3, gt=0)
