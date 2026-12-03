@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================
echo  LC_Structural_AI  P1 연결 확인 (조회 전용)
echo ============================================
echo.

if "%MIDAS_MAPI_KEY%"=="" (
    echo MAPI-Key 가 아직 등록되지 않았습니다.
    echo MIDAS API Settings 에서 MAPI-Key 옆 [Copy] 를 누른 뒤
    echo 여기에 붙여넣고 Enter 를 누르세요. ^(마우스 오른쪽 클릭 = 붙여넣기^)
    echo.
    set /p MIDAS_MAPI_KEY=MAPI-Key:
)
if "%MIDAS_MAPI_KEY%"=="" (
    echo 키가 입력되지 않아 종료합니다.
    pause
    exit /b 1
)
setx MIDAS_MAPI_KEY "%MIDAS_MAPI_KEY%" >nul
echo [OK] MAPI-Key 를 환경변수로 등록했습니다. ^(다음부터는 묻지 않습니다^)
echo.

echo [1/3] 설정 확인
python -m lcs config check
echo.
echo [2/3] MIDAS 연결 및 모델 상태
python -m lcs midas status
echo.
echo [3/3] 조회 엔드포인트 응답 구조 기록
python -m lcs midas probe
echo.
echo 완료. 결과는 runs 폴더에 저장되었습니다. Claude 에게 "실행했어" 라고 알려주세요.
pause
