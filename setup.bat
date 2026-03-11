@echo off
echo ============================================================
echo   IndiaQuant MCP - Windows / Anaconda Setup
echo ============================================================
echo.
echo IMPORTANT: Run this from Anaconda Prompt, not PowerShell.
echo If you see (base) or (indiaquant) at the start of your
echo prompt, you are in the right place.
echo.

python --version
echo.

echo [1/3] Installing conda packages (pre-compiled, no source build)...
echo       Run these manually in Anaconda Prompt if this script fails:
echo.
echo       conda install numpy pandas scipy requests python-dateutil pytz -y
echo       conda install -c conda-forge yfinance -y
echo       pip install mcp
echo.

echo [2/3] Installing mcp via pip...
pip install mcp
if errorlevel 1 (
    echo ERROR: pip install mcp failed. See above.
    pause
    exit /b 1
)

echo.
echo [3/3] Verifying imports...
python -c "import numpy; import pandas; import yfinance; import mcp; print('All packages OK')"
if errorlevel 1 (
    echo ERROR: Import check failed. Run the conda commands above manually.
    pause
    exit /b 1
)

echo.
echo [4/4] Generating Claude Desktop config...
python generate_config.py --write

echo.
echo ============================================================
echo   Setup complete!
echo   Now fully quit Claude Desktop and relaunch it.
echo   Look for the hammer icon in the chat input box.
echo ============================================================
pause
