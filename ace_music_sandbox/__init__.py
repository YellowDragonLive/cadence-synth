"""ace-music-sandbox: Isolated ACE-Music-V1-Flash worker sandbox for VMD Studio."""
from __future__ import annotations

__version__ = "0.1.0"

from ace_music_sandbox.contracts import (
    ACE_MUSIC_RESULT_SCHEMA,
    LYRIC_SEM_SCHEMA,
    ResponsibilityRejectedError,
    SongGenPlan,
    SongGenRequest,
    SongGenResult,
    enforce_responsibility_boundaries,
    load_defaults,
)

__all__ = [
    "__version__",
    "ACE_MUSIC_RESULT_SCHEMA",
    "LYRIC_SEM_SCHEMA",
    "ResponsibilityRejectedError",
    "SongGenPlan",
    "SongGenRequest",
    "SongGenResult",
    "enforce_responsibility_boundaries",
    "load_defaults",
]
