@echo off
setlocal

REM ---- Project root ----
cd /d "%~dp0"

REM ---- Optional: clean mode (before everything else) ----
if /I "%1"=="clean" (
    if exist ".venv" (
        echo [INFO] Removing existing .venv ...
        rmdir /s /q ".venv"
    )
)

REM ---- Checks ----
where py >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python Launcher 'py' not found. Please install Python 3.11.
    exit /b 1
)

where git >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Git not found. Please install Git.
    exit /b 1
)

REM ---- Venv (enforces Python 3.11) ----
if not exist ".venv\Scripts\python.exe" (
    echo [INFO] Creating virtual environment .venv with Python 3.11 ...
    py -3.11 -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create venv with Python 3.11.
        exit /b 1
    )
) else (
    ".venv\Scripts\python.exe" -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 11) else 1)"
    if errorlevel 1 (
        echo [WARN] Existing .venv is not Python 3.11. Recreating ...
        rmdir /s /q ".venv"
        py -3.11 -m venv .venv
        if errorlevel 1 (
            echo [ERROR] Failed to create venv with Python 3.11.
            exit /b 1
        )
    )
)

echo [INFO] Using interpreter:
".venv\Scripts\python.exe" --version
".venv\Scripts\python.exe" -c "import sys; print(sys.executable)"
if errorlevel 1 exit /b 1

REM ---- pip tooling ----
echo [INFO] Upgrading pip/setuptools/wheel ...
".venv\Scripts\python.exe" -m pip install --upgrade pip setuptools wheel
if errorlevel 1 exit /b 1

REM ---- Project dependencies ----
echo [INFO] Installing project and optional dependencies from pyproject.toml ...
".venv\Scripts\python.exe" -m pip install --upgrade --no-cache-dir -e ".[dev,hardware,audio,plotting]"
if errorlevel 1 exit /b 1

echo [INFO] Ensuring pyserial is installed for seat relay support ...
".venv\Scripts\python.exe" -m pip install --upgrade --no-cache-dir pyserial==3.5
if errorlevel 1 exit /b 1

REM ---- pycarmaker (editable) ----
if not exist "pycarmaker\.git" (
    echo [INFO] Cloning pycarmaker ...
    git clone https://github.com/gmnvh/pycarmaker.git
    if errorlevel 1 (
        echo [ERROR] Failed to clone pycarmaker.
        exit /b 1
    )
    cd /d "%~dp0"
) else (
    echo [INFO] pycarmaker already present, updating ...
    REM The patch below works only once, so restore the original file first.
    git -C pycarmaker checkout -- pycarmaker/CarMaker.py
    if errorlevel 1 (
        echo [ERROR] Restoring pycarmaker\CarMaker.py failed.
        exit /b 1
    )
    git -C pycarmaker pull
    if errorlevel 1 (
        echo [ERROR] pycarmaker pull failed.
        exit /b 1
    )
)

REM ---- Patch pycarmaker: syntax fix, quieter logging, robust read conversion ----
echo [INFO] Patching pycarmaker (CarMaker.py) ...
>_patch_carmaker.py echo import pathlib, sys
>>_patch_carmaker.py echo cm = pathlib.Path('pycarmaker/pycarmaker/CarMaker.py')
>>_patch_carmaker.py echo if cm.exists():
>>_patch_carmaker.py echo     text = cm.read_text(encoding='utf-8')
>>_patch_carmaker.py echo     orig = text
>>_patch_carmaker.py echo     idx = 0
>>_patch_carmaker.py echo     while True:
>>_patch_carmaker.py echo         idx = text.find('self.logger.info(', idx)
>>_patch_carmaker.py echo         if idx == -1:
>>_patch_carmaker.py echo             break
>>_patch_carmaker.py echo         paren_count = 0
>>_patch_carmaker.py echo         end_idx = -1
>>_patch_carmaker.py echo         for i in range(idx + 16, len(text)):
>>_patch_carmaker.py echo             if text[i] == '(':
>>_patch_carmaker.py echo                 paren_count += 1
>>_patch_carmaker.py echo             elif text[i] == ')':
>>_patch_carmaker.py echo                 paren_count -= 1
>>_patch_carmaker.py echo                 if paren_count == 0:
>>_patch_carmaker.py echo                     end_idx = i
>>_patch_carmaker.py echo                     break
>>_patch_carmaker.py echo         if end_idx != -1:
>>_patch_carmaker.py echo             call_text = text[idx:end_idx + 1]
>>_patch_carmaker.py echo             commented = ''
>>_patch_carmaker.py echo             for line in call_text.splitlines(keepends=True):
>>_patch_carmaker.py echo                 stripped = line.lstrip()
>>_patch_carmaker.py echo                 indent = line[:len(line) - len(stripped)]
>>_patch_carmaker.py echo                 commented += indent + '# ' + stripped
>>_patch_carmaker.py echo             text = text[:idx] + commented + text[end_idx + 1:]
>>_patch_carmaker.py echo             idx += len(commented)
>>_patch_carmaker.py echo         else:
>>_patch_carmaker.py echo             idx += 1
>>_patch_carmaker.py echo     patched = text.replace('if msg is "":', 'if msg == "":')
>>_patch_carmaker.py echo(
>>_patch_carmaker.py echo     float_old = '                quantity.data = float(rx_list[0][1:])'
>>_patch_carmaker.py echo     float_new = '\n'.join([
>>_patch_carmaker.py echo         '                try:',
>>_patch_carmaker.py echo         '                    quantity.data = float(rx_list[0][1:])',
>>_patch_carmaker.py echo         '                except ValueError:',
>>_patch_carmaker.py echo         '                    quantity.data = rx_list[0][1:].strip()',
>>_patch_carmaker.py echo     ])
>>_patch_carmaker.py echo(
>>_patch_carmaker.py echo     int_old = '                quantity.data = int(rx_list[0][1:])'
>>_patch_carmaker.py echo     int_new = '\n'.join([
>>_patch_carmaker.py echo         '                try:',
>>_patch_carmaker.py echo         '                    quantity.data = int(rx_list[0][1:])',
>>_patch_carmaker.py echo         '                except ValueError:',
>>_patch_carmaker.py echo         '                    quantity.data = rx_list[0][1:].strip()',
>>_patch_carmaker.py echo     ])
>>_patch_carmaker.py echo(
>>_patch_carmaker.py echo     patched = patched.replace(float_old, float_new)
>>_patch_carmaker.py echo     patched = patched.replace(int_old, int_new)
>>_patch_carmaker.py echo(
>>_patch_carmaker.py echo     if patched != orig:
>>_patch_carmaker.py echo         cm.write_text(patched, encoding='utf-8')
>>_patch_carmaker.py echo         print('[PATCH] Applied: logger/syntax/read-conversion fixes in CarMaker.py')
>>_patch_carmaker.py echo     else:
>>_patch_carmaker.py echo         print('[PATCH] Skipped: already patched or pattern not found')
>>_patch_carmaker.py echo else:
>>_patch_carmaker.py echo     print('[PATCH] WARNING: CarMaker.py not found')
>>_patch_carmaker.py echo     sys.exit(1)

".venv\Scripts\python.exe" _patch_carmaker.py
if errorlevel 1 (
    echo [WARN] Patch could not be applied - check path above.
)
del _patch_carmaker.py

REM ---- Install pycarmaker in editable mode (after patching) ----
echo [INFO] Installing pycarmaker in editable mode ...
".venv\Scripts\python.exe" -m pip install -e ".\pycarmaker"
if errorlevel 1 (
    echo [ERROR] pycarmaker installation failed.
    exit /b 1
)

REM ---- Sanity check ----
echo [INFO] Running import check ...
".venv\Scripts\python.exe" -c "import numpy, matplotlib, pygame; from pycarmaker import CarMaker; print('Import check OK')"
if errorlevel 1 (
    echo [ERROR] Import check failed.
    exit /b 1
)

echo.
echo [OK] Setup complete.
echo [INFO] Activate with:
echo        .venv\Scripts\activate
echo [INFO] Run with:
echo        python main.py
pause
endlocal
