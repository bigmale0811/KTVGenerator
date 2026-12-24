@echo off
rem Double-click launcher for karaoke.py
title Karaoke maker
cd /d "%~dp0"
echo ============================================
echo  Karaoke maker  (YouTube -^> vocals removed)
echo ============================================
echo.
set "SRC="
set /p "SRC=Paste YouTube URL or song name, then press Enter: "
if "%SRC%"=="" goto end
set "FMT=mp3"
set /p "FMT=Format mp3 or m4a [mp3]: "
set "LYR=n"
set /p "LYR=Make timed lyrics .lrc too? y/n [n]: "
set "OPT=--no-lyrics"
if /i "%LYR%"=="y" set "OPT="
echo.
python "%~dp0karaoke.py" "%SRC%" --format %FMT% %OPT%
echo.
if errorlevel 1 (echo FAILED. See the messages above.) else (echo Done. Opening the output folder.& if defined KARAOKE_OUT (start "" "%KARAOKE_OUT%") else (start "" "%~dp0output"))
:end
echo.
pause
