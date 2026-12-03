@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  LC_Structural_AI  마지막 모델 적용(MGT·G3)을 되돌리기 (백업으로 복원)
echo  - 바뀌는 내용을 먼저 보여주고, Y 를 입력해야 적용됩니다
echo ============================================
echo.
set LASTRUN=
for /f "delims=" %%d in ('python -c "import pathlib;r=sorted(p.name for p in pathlib.Path('runs').iterdir() if p.is_dir() and (p.name.endswith('_midas_apply_mgt') or p.name.endswith('_midas_apply_g3')));print(r[-1] if r else '')"') do (
    if not defined LASTRUN set LASTRUN=%%d
)
if not defined LASTRUN (
    echo 되돌릴 적용 기록이 없습니다.
    pause
    exit /b 1
)
echo 되돌릴 적용 기록: %LASTRUN%
echo.
python -m lcs midas restore --from %LASTRUN% --interactive --verify-endpoints
echo.
echo 완료. Claude 에게 "실행했어" 라고 알려주세요.
pause
