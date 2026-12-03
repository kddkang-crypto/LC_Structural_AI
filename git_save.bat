@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  LC_Structural_AI  변경 내용 저장 (Git 기록 + GitHub 업로드)
echo ============================================
echo.
for /f "delims=" %%i in ('git status --porcelain') do goto :has_changes
echo 바뀐 내용이 없습니다.
pause
exit /b 0
:has_changes
echo [바뀐 파일]
git status --short
echo.
set "MSG=%~1"
if "%MSG%"=="" set /p MSG=무엇을 바꿨는지 한 줄로 적어 주세요 (그냥 Enter = 날짜로 저장): 
if "%MSG%"=="" set "MSG=작업 저장 %DATE% %TIME:~0,5%"
git add -A
git commit -m "%MSG%"
git remote get-url origin >nul 2>nul
if not errorlevel 1 git push
echo.
git log --oneline -5
echo.
pause
