@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  LC_Structural_AI  유효강성 검토용 하중케이스 확인 (모델 변경 없음)
echo  규칙: 고정하중 전부 x1.0, 활하중 전부 x0.25, 적설하중 전부 x0.2
echo  모델을 MGT 로 내보내 현재 입력값과 규칙을 비교합니다.
echo ============================================
echo.
python -m lcs midas check-effstiff
echo.
echo 완료. Claude 에게 "실행했어" 라고 알려주세요.
pause
