@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  LC_Structural_AI  해석 결과를 엑셀에 쓰고 고차모드_판정 실행 (MIDAS 변경 없음)
echo  엑셀 판정과 Python 판정을 비교합니다.
echo ============================================
echo.
python -m lcs excel fill-results
echo.
echo 완료. Claude 에게 "실행했어" 라고 알려주세요.
pause
