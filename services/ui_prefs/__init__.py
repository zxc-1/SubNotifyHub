"""UI preferences service."""

from .usecases import UiPrefsUsecase as UiPrefsUsecase
from .usecases import get_ui_prefs_usecase as get_ui_prefs_usecase

__all__ = [
    "UiPrefsUsecase",
    "get_ui_prefs_usecase",
]
