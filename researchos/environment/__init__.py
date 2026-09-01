"""ResearchOS environment package — detection and fingerprinting."""

from researchos.environment.detect import EnvironmentSource, detect_environment
from researchos.environment.fingerprint import (
    EnvironmentDifference,
    EnvironmentFingerprint,
    compare_environments,
    freeze_environment,
)

__all__ = [
    "EnvironmentSource",
    "EnvironmentFingerprint",
    "EnvironmentDifference",
    "detect_environment",
    "freeze_environment",
    "compare_environments",
]
