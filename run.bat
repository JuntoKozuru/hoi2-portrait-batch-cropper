@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

set "SCRIPT_DIR=%~dp0"
set "SCRIPT_NAME=hoi2_portrait_batch_cropper.py"

echo ============================================
echo  HoI2 Icon Portrait Cropper 起動チェック
echo ============================================
echo.

REM --- Pythonの存在確認 ---
where python >nul 2>nul
if errorlevel 1 (
    echo [エラー] Pythonが見つかりません。
    echo https://www.python.org/downloads/ からインストールしてください。
    echo インストール時に「Add python.exe to PATH」にチェックを入れてください。
    echo.
    pause
    exit /b 1
)

for /f "delims=" %%P in ('python -c "import sys; print(sys.executable)" 2^>nul') do set "PY_EXE=%%P"
echo 使用するPython: !PY_EXE!
echo.

REM --- tkinter(GUI機能)の存在確認 ---
python -c "import tkinter" >nul 2>nul
if errorlevel 1 (
    echo [エラー] このPythonにはtkinterが含まれていません。
    echo Python公式インストーラでインストールし直すか、tkinterを含むPython環境を使用してください。
    echo.
    pause
    exit /b 1
)
echo tkinter: OK

REM --- Pillow(必須)の確認・インストール ---
python -c "import PIL" >nul 2>nul
if errorlevel 1 (
    echo Pillow が見つかりません。インストールします...
    python -m pip install pillow
    if errorlevel 1 (
        echo [エラー] Pillowのインストールに失敗しました。ネットワーク接続を確認してください。
        echo.
        pause
        exit /b 1
    )
    echo Pillow のインストールが完了しました。
) else (
    echo Pillow: OK
)

REM --- tkinterdnd2(任意・ドラッグ&ドロップ用)の確認・インストール ---
python -c "import tkinterdnd2" >nul 2>nul
if errorlevel 1 (
    echo tkinterdnd2 が見つかりません。インストールします ドラッグ^&ドロップ機能用・任意 ...
    python -m pip install tkinterdnd2
    if errorlevel 1 (
        echo [警告] tkinterdnd2のインストールに失敗しました。
        echo ドラッグ^&ドロップ機能なしでツールを起動します。
    ) else (
        echo tkinterdnd2 のインストールが完了しました。
    )
) else (
    echo tkinterdnd2: OK
)

echo.
echo ------------------------------------------------
echo  ツールを起動します...
echo ------------------------------------------------
echo.

cd /d "%SCRIPT_DIR%"

if not exist "%SCRIPT_NAME%" (
    echo [エラー] %SCRIPT_NAME% が見つかりません。
    echo このbatファイルと同じフォルダにスクリプトを置いてください。
    echo.
    pause
    exit /b 1
)

python "%SCRIPT_NAME%"

if errorlevel 1 (
    echo.
    echo [エラー] ツールの実行中にエラーが発生しました。上記のメッセージを確認してください。
    echo.
    pause
)

endlocal
