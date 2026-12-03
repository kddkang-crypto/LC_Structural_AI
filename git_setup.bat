@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  LC_Structural_AI  Git 저장소 만들기 (처음 한 번만)
echo ============================================
echo.
where git >nul 2>nul
if errorlevel 1 (
    echo Git 을 찾을 수 없습니다. Git 설치 후 이 창을 닫고 새로 실행하세요.
    pause
    exit /b 1
)
git --version
echo.

git config --global user.name >nul 2>nul
if not errorlevel 1 goto :have_name
set /p GITNAME=기록에 남길 이름 (예: 홍길동): 
git config --global user.name "%GITNAME%"
:have_name
git config --global user.email >nul 2>nul
if not errorlevel 1 goto :have_email
set /p GITEMAIL=기록에 남길 이메일: 
git config --global user.email "%GITEMAIL%"
:have_email
echo 기록자: 
git config --global user.name
git config --global user.email
echo.

if exist ".git" goto :have_repo
git init -b main
:have_repo

git add -A
echo [저장될 파일]
git status --short
echo.
git commit -m "LC_Structural_AI v0.4.0: P1 통신, P2 결과 조회, 해석 실행, P3 MGT 입력 (실기 검증 전)"
echo.
echo [기록]
git log --oneline -5
echo.
echo 완료. Claude 에게 "실행했어" 라고 알려주세요.
pause
