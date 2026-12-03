@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo  LC_Structural_AI  G3 기본값 입력 (패널존, 하중-질량, RC 설계기준, 강도감소계수)
echo  계획을 먼저 보여주고 Y 를 입력해야 모델이 바뀝니다. 적용 전 값은 백업됩니다.
echo ============================================
echo.
echo  강도감소계수 기준을 고르세요
echo    1 = 설계기준   2 = 진단기준   3 = 내진기준
set CRIT=
set /p SEL=번호 입력 (그냥 Enter = 3 내진기준): 
if "%SEL%"=="1" set CRIT=design
if "%SEL%"=="2" set CRIT=diagnosis
if not defined CRIT set CRIT=seismic
echo.
echo  적설하중 케이스가 있으면 평지붕 적설하중 Pf (kN/m2) 를 입력하세요.
echo  1.5 초과면 질량에 20%% 반영합니다. 적설하중이 없으면 그냥 Enter.
set PF=
set /p PF=Pf: 
set PFOPT=
if defined PF set PFOPT=--snow-pf %PF%
echo.
python -m lcs midas apply-g3 --criteria %CRIT% %PFOPT% --interactive --verify-endpoints
echo.
echo 완료. Claude 에게 "실행했어" 라고 알려주세요.
pause
