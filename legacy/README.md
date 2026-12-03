# legacy

기존 프로그램 원본. 수정하지 않고 결과 비교 기준으로만 쓴다.

- Pushover_Seismic_Loads.py: 2026-12-02 공유받은 버전 (원본 위치 C:\midas_auto)
- 엑셀 템플릿 원본: C:\midas_auto\xlsx\Pushover_Seismic_Loads.xlsm
- vba/Module1~3.bas: 엑셀 VBA 매크로 내보내기 (2026-12-03 공유, cp949·CRLF 원본 바이트 그대로, `.gitattributes` 에서 `-text`)
  - Module1 `고차모드_판정`: 층별 90% 모드 ÷ 1차 모드 층전단력 > 130% 판정 (결정 #6·6-1)
  - Module2 푸시오버 하중 (`C:\TXT\Seismic_Load.txt`): Ex_PO/Ey_PO SEIS, 제어절점, PUSHOVER-CTRL, PO_X/Y(±) — #16 원본
  - Module3 `Spectrum_Function` (`C:\TXT\Spectrum.txt`): G3~G7 블록 (PANEL-ZONE·LOADTOMASS·유효강성·DGN-CONC·SFUNCTION·EIGEN-CTRL·SPLDCASE)
  - 읽을 때: `python -c "print(open('legacy/vba/Module2.bas',encoding='cp949').read())"`
