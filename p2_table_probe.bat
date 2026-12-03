@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo LC_Structural_AI  P2 결과 표 2차 탐색 (조회 전용, 해석 결과가 있는 상태에서 실행)
echo.
python -m lcs midas table-probe --round 2
echo.
echo 완료. Claude 에게 "실행했어" 라고 알려주세요.
pause
