@echo off
setlocal
cd /d "%~dp0"
if not defined LOCALAPPDATA exit /b 1
set "RAZERIMAGELAB_DATA_DIR=%LOCALAPPDATA%\RAZERImageLab\preview-0.18"
set "RAZERIMAGELAB_SETTINGS_DIR=%RAZERIMAGELAB_DATA_DIR%\settings"
set "OPENAI_API_KEY="
set "GEMINI_API_KEY="
set "GOOGLE_API_KEY="
set "DEEPSEEK_API_KEY="
set "IMAGELAB_API_KEY="
set "RAZERIMAGELAB_DATASET="
echo Starting ImageLab with a separate preview workspace and settings.
"%~dp0RAZERImageLab.exe" --runs-dir "%RAZERIMAGELAB_DATA_DIR%\runs" --dataset "%~dp0_internal\datasets"
if errorlevel 1 pause
endlocal
