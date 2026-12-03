@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  LC_Structural_AI  P2: 해석 실행 + 결과 표 탐색
echo  MIDAS 실행 + API Connected + 이번 건물 모델이 열려 있어야 합니다.
echo ============================================
echo.
echo [1/2] 해석 실행 (계획을 보여준 뒤 Y 를 입력해야 실행됩니다)
python -m lcs midas analyze --interactive
if errorlevel 1 (
    echo.
    echo 해석이 실행되지 않았거나 실패했습니다. 위 메시지를 확인하세요.
    pause
    exit /b 1
)
echo.
echo [2/2] 결과 표 탐색 (조회 전용)
python -m lcs midas table-probe
echo.
echo 완료. Claude 에게 "실행했어" 라고 알려주세요.
pause
