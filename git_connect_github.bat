@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  LC_Structural_AI  GitHub 연결 (처음 한 번만)
echo  GitHub 에 빈 비공개 저장소를 먼저 만들어 두세요.
echo ============================================
echo.
git remote get-url origin >nul 2>nul
if not errorlevel 1 goto :have_remote
echo GitHub 저장소 주소를 붙여넣으세요 (예: https://github.com/아이디/LC_Structural_AI.git)
set /p REPOURL=주소: 
git remote add origin "%REPOURL%"
:have_remote
echo 연결 주소:
git remote get-url origin
echo.
echo 업로드합니다. 처음에는 GitHub 로그인 창이 뜰 수 있습니다.
git push -u origin main
if errorlevel 1 (
    echo.
    echo 업로드에 실패했습니다. 위 메시지를 Claude 에게 알려주세요.
    pause
    exit /b 1
)
echo.
echo 완료. Claude 에게 "실행했어" 라고 알려주세요.
pause
