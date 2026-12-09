@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  LC_Structural_AI  변경 내용 저장 (Git 기록 + GitHub 업로드)
echo ============================================
echo.
for /f "delims=" %%i in ('git status --porcelain') do goto :has_changes
echo 바뀐 파일은 없습니다.
git remote get-url origin >nul 2>nul
if errorlevel 1 goto :no_push
set "AHEAD=0"
for /f %%n in ('git rev-list --count @{u}..HEAD 2^>nul') do set "AHEAD=%%n"
if "%AHEAD%"=="0" (
    echo GitHub 에도 모두 올라가 있습니다.
    goto :done
)
echo GitHub 에 아직 올리지 않은 기록 %AHEAD%개를 올립니다.
git push
goto :done
:no_push
echo GitHub 연결(origin)이 없어 올리지 않습니다.
:done
echo.
git log --oneline -5
echo.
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
