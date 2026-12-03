@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  LC_Structural_AI  유효강성 검토용 하중케이스 입력 (검증 실행)
echo  규칙: 고정하중 전부 x1.0, 활하중 전부 x0.25, 적설하중 전부 x0.2
echo  MGT Command Shell(Ctrl+F12) 화면 자동조작으로 입력합니다.
echo   - 적용 전 모델을 MGT 로 내보내 백업하고, 적용 후 다시 내보내 확인합니다
echo   - 실행 중에는 마우스·키보드를 건드리지 마세요
echo   - 멈추려면 마우스를 화면 왼쪽 위 모서리로 옮기세요
echo ============================================
echo.
python -m lcs midas apply-effstiff --interactive --verify-endpoints
echo.
echo 완료. Claude 에게 "실행했어" 라고 알려주세요.
pause
