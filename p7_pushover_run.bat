@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  LC_Structural_AI  푸시오버 해석 (Pushover.py 의 API 판)
echo  해석은 MIDAS API, 힌지 초기화/갱신과 성능곡선 창만 화면 자동조작입니다.
echo  실행 중에는 마우스와 키보드를 건드리지 마세요.
echo  중단: 마우스를 화면 왼쪽 위 모서리로 옮기거나 ESC
echo ============================================
echo.
set /p PERIOD=재현주기 (1000 / 1400 / 2400, 기본 1000): 
if "%PERIOD%"=="" set PERIOD=1000
python -m lcs pushover run --period %PERIOD% --interactive
echo.
echo 완료. Claude 에게 "실행했어" 라고 알려주세요.
pause
