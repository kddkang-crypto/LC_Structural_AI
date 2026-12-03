@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  LC_Structural_AI  G3 기본값 현재 상태 조회 (조회 전용, 모델 변경 없음)
echo  MIDAS GEN NX 에 모델이 열려 있고 API 가 Connected 여야 합니다.
echo ============================================
echo.
python -m lcs midas probe
echo.
echo 완료. Claude 에게 "실행했어" 라고 알려주세요.
pause
