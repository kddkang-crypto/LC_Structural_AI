@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  LC_Structural_AI  필요 없어진 파일 정리 (2026-12-03 목록)
echo ============================================
echo.
echo [지울 파일]
if exist "p2_table_probe.bat" echo   p2_table_probe.bat
if exist "git_setup.bat" echo   git_setup.bat
echo.
echo [지울 실행 기록 폴더 - runs\]
if exist "runs\20261202-170353_midas_probe" echo   20261202-170353_midas_probe
if exist "runs\20261202-170353_midas_status" echo   20261202-170353_midas_status
if exist "runs\20261202-170639_midas_probe" echo   20261202-170639_midas_probe
if exist "runs\20261202-170639_midas_status" echo   20261202-170639_midas_status
if exist "runs\20261202-171130_midas_probe" echo   20261202-171130_midas_probe
if exist "runs\20261202-171130_midas_status" echo   20261202-171130_midas_status
if exist "runs\20261202-171853_midas_table_probe" echo   20261202-171853_midas_table_probe
if exist "runs\20261202-172603_midas_table_probe" echo   20261202-172603_midas_table_probe
if exist "runs\20261202-173015_midas_table_probe" echo   20261202-173015_midas_table_probe
echo.
set /p OK=위 항목을 삭제할까요? 되돌릴 수 없습니다. (Y/N): 
if /i not "%OK%"=="Y" (
    echo 취소했습니다.
    pause
    exit /b 0
)
if exist "runs\20261202-170353_midas_probe" rd /s /q "runs\20261202-170353_midas_probe"
if exist "runs\20261202-170353_midas_status" rd /s /q "runs\20261202-170353_midas_status"
if exist "runs\20261202-170639_midas_probe" rd /s /q "runs\20261202-170639_midas_probe"
if exist "runs\20261202-170639_midas_status" rd /s /q "runs\20261202-170639_midas_status"
if exist "runs\20261202-171130_midas_probe" rd /s /q "runs\20261202-171130_midas_probe"
if exist "runs\20261202-171130_midas_status" rd /s /q "runs\20261202-171130_midas_status"
if exist "runs\20261202-171853_midas_table_probe" rd /s /q "runs\20261202-171853_midas_table_probe"
if exist "runs\20261202-172603_midas_table_probe" rd /s /q "runs\20261202-172603_midas_table_probe"
if exist "runs\20261202-173015_midas_table_probe" rd /s /q "runs\20261202-173015_midas_table_probe"
if exist "p2_table_probe.bat" del /q "p2_table_probe.bat"
if exist "git_setup.bat" del /q "git_setup.bat"
echo.
echo 삭제 완료.
echo 지운 bat 파일 기록을 Git 에 남기려면 git_save.bat 을 실행하세요 (메시지 예: 탐색용 파일 정리).
echo 이 정리 파일(cleanup_20261203.bat)도 이제 지워도 됩니다.
pause
