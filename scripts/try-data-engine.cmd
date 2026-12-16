@echo off
setlocal
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
  echo Run uv sync --locked in the project folder first.
  pause
  exit /b 1
)
rem Separate tasks, model settings and usage ledger for this source preview.
set "RAZERIMAGELAB_DATA_DIR=%CD%\build\data-engine-preview"
set "RAZERIMAGELAB_SETTINGS_DIR=%RAZERIMAGELAB_DATA_DIR%\settings"
if not defined RAZERIMAGELAB_OCR_MODELS if exist "%LOCALAPPDATA%\RAZERImageLab\settings\local-ocr-models.txt" (
  set /p RAZERIMAGELAB_OCR_MODELS=<"%LOCALAPPDATA%\RAZERImageLab\settings\local-ocr-models.txt"
)
echo ImageLab Data Engine preview - separate workspace and settings
".venv\Scripts\python.exe" -B -m game_edit.desktop %*
if errorlevel 1 pause
