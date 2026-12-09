# MIDAS API 검증 기록

검증 수준: L0 연결 · L1 조회 · L2 쓰기 · L3 해석 · L4 동등성
검증이 끝나면 `config\endpoints.json` 의 해당 항목 `status`, `verified_version`, `verified_date`, `note` 를 갱신한다.

## 환경

| 항목 | 값 |
| --- | --- |
| Base URL | https://moa-engineers.midasit.com:443/gen |
| MIDAS GEN NX 버전 | (기록) |
| Python 버전 | (기록) |
| 시험 모델 | T1: (기록) / T2: 00_Pushover_Seismic_Loads.xlsm 대상 건물 (B1~PHRF) |

## L0 연결

| 시험 | 방법 | 기대 결과 | run_id | 결과 |
| --- | --- | --- | --- | --- |
| 정상 연결 | MIDAS 실행 + 모델 열림 → `midas status` | status=ok | 20261202-170751_midas_status | **확인**: ok, 단위 kN·mm, 6개 층, 응답 60~100 ms |
| MIDAS 꺼짐 | MIDAS 종료 → `midas status` | 원문 기록 | 20261202-171130_midas_status | **확인**: Disconnected 와 동일한 HTTP 404 `client does not exist`. 두 경우는 응답으로 구분 불가 → MIDAS_NOT_CONNECTED 안내문에 세 원인 모두 표시 |
| API 미연결 (Disconnected) | API Settings Status = Disconnected → `midas status` | 원문 기록 | 20261202-170353_midas_status | **확인**: HTTP 404, `{"error":{"message":"client does not exist"}}`, 응답 125 ms. 서버 접속·HTTPS 정상. MIDAS_NOT_CONNECTED 로 분류하도록 반영 (v0.1.1) |
| 모델 미개방 | 새 문서 없이 → `midas status` | 오류 원문 기록 | | |
| 키 오류 | MIDAS_MAPI_KEY 를 틀린 값으로 → `midas status` | MAPI_KEY_INVALID | | |

## L1 조회

run: 20261202-170751_midas_probe · 모델: 00_Pushover_Seismic_Loads.xlsm 대상 건물(B1~PHRF) · 원문: `tests/fixtures/genx_20261202/`

| 엔드포인트 | 결과 | 대조 기준 | 비고 |
| --- | --- | --- | --- |
| GET /db/UNIT | 확인 | - | kN, mm, kcal, C |
| GET /db/STOR | 확인 | 엑셀 Story 시트 | 6개 층 이름·레벨 일치. 층 ID 가 1,2,4,6,8,10 으로 비연속 → ID 로 순서를 가정하면 안 됨 |
| GET /db/STLD | 확인 | - | DL, LL, Ex_PO, Ey_PO |
| GET /db/EIGV | 확인 | 지진하중!F1 | LANCZOS, iFREQ=12 |
| GET /db/SPFC | 확인 | 엑셀 I2:J160 | 159점 모두 일치 (주기 최대차 5×10⁻⁷ = MGT 6자리 반올림, 값 최대차 5×10⁻¹³) |
| GET /db/SPLC | 확인 | C:\TXT\Spectrum.txt | Rx 1~7, Ry 1~5, Rx_PO 2, Ry_PO 1 모드 사용 — 전부 일치 |
| POST /post/TABLE `EIGENVALUEMODE` | **확인** | 엑셀 Mode_Shape | run 20261202-173246. 주기·질량참여율은 응답의 `SUB_TABLES` ("EIGENVALUE ANALYSIS", "MODAL PARTICIPATION MASSES PRINTOUT (1)" 등)에 있음. 주기 12개, 질량참여율 144개 값, 방향별 요약(1차 모드·90% 모드·총합) 모두 일치 |
| POST /post/TABLE `STORY_SHEAR_FOR_RS` | **확인** | 엑셀 Input | 24행 × 12개 값 = 288개 모두 일치. 하중케이스 이름은 `Rx(RS)` 형식 |
| POST /post/TABLE `STORYWEIGHT` | 확인 | - | 해석 없이도 조회됨 (대조군) |
| 고차모드 판정 (Python 재현) | **확인** | 엑셀 고차모드 시트 | 4개 층 Ratio·판정 모두 일치 |

## L3 해석

| 엔드포인트 | 결과 | 비고 |
| --- | --- | --- |
| POST /doc/ANAL | **확인** | run 20261202-172558. 요청 `{"Argument": {}}` → 해석이 끝난 뒤 `{"message":"MIDAS GEN NX command complete"}` 응답 (동기 실행, 4.1초). 승인 절차 거쳐 호출 |

## L2 쓰기 (P3)

| 엔드포인트 | 결과 | 비고 |
| --- | --- | --- |
| POST /db/EIGV | **확인** (12/3) | run 20261203-105704. 고유치 조건이 없는 모델에 생성 → HTTP 201, 재조회 전 필드 일치. 0.17초 |
| PUT /db/EIGV | **확인** (12/3) | run 20261203-110732. iFREQ 12→15 한 항목만 바뀌는 계획 → HTTP 200, 재조회 일치. 0.08초. 복원(15→12)도 HTTP 200·일치 (run 20261203-111513) | 본문 `{"Assign": {"1": {TYPE, iFREQ, bMINMAX, bSTRUM}}}` (GET 응답과 같은 구조) |
| POST /db/SPFC | **확인** (12/3) | run 20261203-105704. 스펙트럼 함수(159점) 생성 → HTTP 201, 재조회 전 필드 일치. 0.11초 |
| PUT /db/SPFC | 미시험 | GET 응답과 같은 구조. MGT 변환 결과가 실측 모델과 전 필드 일치(합성 1차 MGT 기준) |
| POST /db/SPLC | **확인** (12/3) | run 20261203-110409. 하중케이스 4개 생성, 각 0.11~0.14초, 재조회 전 필드 일치 |
| PUT /db/SPLC | **확인** (12/3) | run 20261203-111513 (복원). 하중케이스 4개 aUSEMODE 수정 → 각 HTTP 200, 0.08~0.12초, 재조회 일치 |

- 실제 1차 Spectrum.txt(2026-12-03)가 변환기 시험용 재구성 파일과 바이트 단위로 동일 → 변환기 검증 완료 (tests/fixtures/mgt/Spectrum_stage1_real_20261203.txt)
- 1차·2차 적용 후 모델의 EIGV·SPFC·SPLC 가 12/2 원래 모델(tests/fixtures/genx_20261202)과 전 필드 일치 → 지워졌던 해석 조건을 API 로 완전히 복원
- 비어 있는 항목을 GET 하면 `{"message": ""}` 가 온다 (레코드 없음으로 처리)

- **MIDAS 자동 변경(중요)**: EIGV iFREQ 를 12→15 로 올리자 MIDAS 가 스펙트럼 하중케이스 4개의 `aUSEMODE` 끝에 13~15 모드를 **bUSE=True** 로 스스로 추가했다 (run 20261203-110732 의 backup/after 비교). Rx_PO 처럼 지배모드 1개만 써야 하는 케이스가 조용히 바뀐다는 뜻. 대응: ① 적용 후 계획 밖 변경을 `side_effects` 로 보고하고 경고 `UNPLANNED_CHANGES` 를 낸다 ② P5 에서 Eigen 개수를 늘린 뒤에는 반드시 SPLC 를 다시 써서 사용 모드를 확정한다. 복원(15→12)은 EIGV 를 먼저 줄이고 SPLC 를 원래 12개 목록으로 덮어써 원상 복구됨
- 쓰기 검증 범위 완료: 생성(POST) · 수정(PUT) · 복원. 남은 후보는 PUT /db/SPFC (스펙트럼 값이 바뀌는 경우에만 쓰임)

검증 방법: `p3_apply_mgt.bat` (= `apply-mgt --interactive --verify-endpoints`). 적용 후 GET 재확인이 모두 통과하면 verified 로 바꾼다.

## G3 기본값 (P3, 2026-12-03)

조회 run 20261203-115304 (`p3_g3_probe.bat`). 6개 모두 HTTP 200.

| 엔드포인트 | 조회 | 응답 키 | 이번 모델 값 | G3 기본값과 비교 |
| --- | --- | --- | --- | --- |
| /db/PZEF | **확인** | PZEF | OPT_OFFSET true, OFFS_FACTOR 0.5, OUTPUT_POSITION 2 | 같음 |
| /db/LTOM | **확인** | LTOM | XY, 4종 모두 변환, GRAV 9806, DL×1 | 협의 #20 적용 시 LL2(창고)×0.25, LL3(영구설비)×1.0 추가 |
| /db/DCON | **확인** | DCON | KDS 41 20 : 2022 | 같음 |
| /DESIGN/RC/DRC | **확인** | DCON | /db/DCON 과 같은 내용 | — |
| /DESIGN/RC/KDS-41-20-2022/DCO | **확인** | DCORC | SEISMIC_PROV false 등 | 기존 MGT "NO" 와 같음 (쓰기 대상 아님) |
| /DESIGN/RC/KDS-41-20-2022/SRDF | **확인** | SRDFRC | φ 모두 1 | 내진기준과 같음 |

- 유효강성 검토용 하중케이스(*SET-LOAD-CASE-FOR-CHECK-EFFECTIVE-STIFFNESS)는 공식 매뉴얼에 엔드포인트가 없음 → 계획에 직접 입력할 값으로 안내
- 쓰기 결과 (run 20261203-120301, `p3_apply_g3.bat`, 진단기준 선택):
  - PUT /db/LTOM **확인**: 질량 반영 하중 [DL×1] → [DL×1, LL2×0.25, LL3×1]. HTTP 200, 0.09초, 재조회 일치
  - PUT /DESIGN/RC/KDS-41-20-2022/SRDF **확인**: φ (1,1,1,1) → (1, 0.85, 0.8, 0.8). HTTP 200, 0.12초, 재조회 일치
  - 계획 밖 변경(side_effects) 없음. PZEF·DCON 은 이미 기본값이라 쓰지 않음 (PUT 미시험)
  - PUT /db/PZEF **확인** (run 20261203-155544_midas_apply_g3, GEN NX 2026, 2026-12-03): (false, 1, 1) → (true, 0.5, 2), HTTP 200,
    재조회 일치, 계획 밖 변경 없음. 같은 실행에서 PUT /db/LTOM [] → [DL×1] 도 재확인 일치
- PUT /db/SPFC **확인** (run 20261209-123047_midas_apply_mgt, 계획 20261209-123012, GEN NX 2026, 2026-12-09, 사용자 채팅 승인 검증 실행):
  다른 모델(B1~PHF)의 KDS(41-17-00:2019) 함수 수정. Site S2→S3, Fa/Fv 1.400/1.424→1.548/1.624, Sds/Sd1 0.411/0.167→0.454/0.191,
  SCALE 1.5→1, aFUNC 159점 값 변경. HTTP 200, 0.19초, 재조회 전 필드 일치(all_verified), 계획 밖 변경(side_effects) 없음
- MGT 입출력: 공식 매뉴얼에 POST /doc/IMPORTMXT, /doc/EXPORTMXT 가 있음 (본문 {"Argument": "파일 경로"}).
  협의 #8 의 "MGT 직접 실행 기능 확인 안 됨"을 정정. 내보내기로 유효강성 하중케이스를 읽는 시험부터 진행 (`p3_export_mgt.bat`).
  가져오기가 현재 모델에 병합(MGT Command Shell 과 같음)인지 새 모델 생성인지는 복사본 모델에서 확인 후 사용
- POST /doc/EXPORTMXT **확인** (run 20261203-121000): HTTP 200, 0.24초, 406 KB, 블록 66개, **cp949** 인코딩.
  내보낸 값이 API 와 일치: LOADTOMASS "DL, 1, LL2, 0.25, LL3, 1", DGN-CONC φ 줄 "NO, 1, 1, 0.85, 0.8, 0.8 …"(진단기준),
  유효강성 블록 "DL, 1 / LL, 0.25" → φ 대응(MGT 2~5번째 값 = SRDF PHI_T·C1·C2·V)도 실측으로 확인
- POST /doc/IMPORTMXT **사용 금지 (rejected)**: 유효강성 블록 4줄만 담은 MGT(88바이트)를 가져오기 → 24~30초 뒤 MIDAS 세션 끊김
  ("알 수 없는 에러가 발생하여 세션이 끊기지 않았습니다…"), 메시지창에 "Masonry Infill Strut 양단 절점이 … Assign Masonry Infill Strut
  정보를 삭제합니다 (Element 1130·1135·1136)". 2회 재현 (run 20261203-122420, 122559). 오류가 기존 모델 요소를 가리키므로 현재 모델에 덧붙인 뒤
  모델 재점검 과정에서 문제가 난 것으로 판단. 같은 모델에 MGT Command Shell 로 Spectrum.txt 를 실행할 때는 이 메시지가 전혀 나오지 않음(사용자 확인)
  → API 가져오기는 Command Shell 과 다르게 동작 → 모델 손상 위험. 유효강성 하중케이스는 MIDAS 직접 입력 + `check-effstiff`(내보내기 비교)로 확인

## MGT Command Shell 화면 자동조작 (2026-12-03, 검증 전)

- 공식 매뉴얼(MIDAS API Online Manual, DOC 11개: NEW·OPEN·CLOSE·SAVE·SAVEAS·STAGAS·IMPORT·IMPORTMXT·EXPORT·EXPORTMXT·ANAL)에
  Command Shell 전용 엔드포인트 없음. IMPORTMXT 상세 페이지에도 병합/새 모델 설명 없음
- 실패한 IMPORTMXT 파일(run 20261203-122420)은 *UNIT 없이 블록만, LF 줄바꿈. Command Shell 로 정상 실행된 Spectrum.txt 는 *UNIT 포함
- 구현: `lcs/midas/gui_shell.py` (기존 프로그램과 같은 조작 순서), registry `GUI MGT_COMMAND_SHELL` = candidate.
  보내는 텍스트: 현재 *UNIT + 유효강성 블록, CRLF. 적용 전후 MGT 내보내기로 대상 블록 일치·나머지 블록 불변 확인
- 검증 실행: `p3_apply_effstiff.bat` → 결과 run_id·GEN NX 버전을 여기 기록한 뒤 verified 로 바꾼다
- 1차 검증 실행 run 20261203-155120 (GEN NX 2026, 유효강성 블록을 지운 모델): **입력 자체는 성공** — 메시지창 "Execute MGTX command -
  0 error(s), 0 warning(s)", 재내보내기에서 블록 [DL 1, LL 0.25] 생성, 다른 블록 변화 없음(블록 61→62), 모델 지문 같음.
  **Close 단계 실패**: 기존 프로그램 Close.png 가 현재 Close 버튼과 맞지 않음, Command Shell 창이 최상위 창 목록에 없음(제목으로 닫기 불가)
  → 실제 화면에서 Close_shell.png 캡처해 우선 사용. Close 까지 통과하는 실행 1회 후 verified
- 2차 검증 실행 run 20261203-160016 (사용자가 블록 다시 삭제): **전 단계 통과** — 창 활성화 → 열기·붙여넣기 → Run → Close(창 제목으로 닫기).
  재내보내기 [DL 1, LL 0.25] 일치, 다른 블록 변화 없음(64→65), 모델 지문 같음 → `GUI MGT_COMMAND_SHELL` **verified**.
  참고: 1차에서는 창이 최상위 창 목록에 없었고 이번에는 있었음 → 창 닫기·이미지 두 방법을 모두 유지

## API 변경이 해석 뒤 사라짐 (2026-12-03) — 원인: 실행 중 MIDAS 에서 다른 파일을 엶 (사용자 확인, API 문제 아님)

- 대응 후보: run 중 모델 지문(UNIT+STOR)만으로는 같은 구조의 다른 파일을 구분하지 못함 → 단계마다 대상 값 재확인 필요

- seismic run 20261203-153747: PUT /db/EIGV 12→15 재조회 15 확인 → POST /doc/ANAL(8.5초) → 결과 모드 12개, GET /db/EIGV = 12.
  1차에서 MIDAS 가 자동 추가한 SPLC 모드 13~15 도 사라짐 → 저장하지 않은 API 변경 전체가 해석 시점에 버려진 것으로 추정
- 2차 PUT /db/SPLC(모드 15개)는 "응답스펙트럼하중조건 데이터(이름:Rx)에 오류가 있습니다.(항목:Mode Shape Factor)" 로 거부 (모드 12개 모델)
- 확인 시험: 복사본으로 SAVEAS → EIGV 15 → SAVE → ANAL → EIGV·모드 수 확인 (`midas save`)

## 삭제 후 재입력 시험 (2026-12-03, GEN NX 2026)

사용자가 MIDAS 에서 고유치 조건·스펙트럼 함수·스펙트럼 하중케이스·유효강성 하중케이스·하중→질량(DL)·패널존을 지운 뒤 도구로 다시 입력.

| 순서 | run | 결과 |
| --- | --- | --- |
| 유효강성 하중케이스 | 20261203-155120_midas_apply_effstiff | Command Shell 로 [DL 1, LL 0.25] 생성, 다른 블록 변화 없음. Close 클릭만 실패 (이미지 교체) |
| G3 패널존·하중→질량 | 20261203-155544_midas_apply_g3 | PZEF (true, 0.5, 2), LTOM [DL×1] 재조회 일치 |
| seismic run | 20261203-155659_seismic_run | 1차 EIGV·SPFC 생성(POST) → 해석 → 2차 SPLC 4개 생성(POST) → 해석. 질량 100%, 고차모드 비율·판정이 삭제 전 run 20261203-154413 과 소수 4자리까지 같음, 엑셀 = Python |

## 남은 L0 시험

- 키 오류: 환경변수를 틀린 값으로 바꾸고 `midas status` → 응답 원문 기록

## 관찰 사항

- 결과 표가 `{"message": ""}`(빈 응답)로 오는 경우: 해석 조건(고유치·스펙트럼 하중케이스)이 없는 모델로 해석했을 때 (2026-12-02). 해석 계획 단계에서 경고하도록 반영

- SPFC 의 `VAL.R_` 와 aFUNC 값(이미 IE/R 반영)의 관계: R=1 이라 이중 적용 여부를 판별할 수 없음 (협의 #17). R≠1 시험 모델로 확인 필요
- 모델 지문은 현재 UNIT+STOR 해시. 하중·스펙트럼 변경은 감지하지 못하므로 P3 에서 대상 엔드포인트를 확장

## 푸시오버 엔드포인트 (2026-12-09, GEN NX 2026) — run 20261209-145108_midas_probe, 20261209-145346_pushover_check

근거: MIDAS JSON Manual (support.midasuser.com, Online Help_MIDAS API > JSON Manual, 2026-12-09 확인).
푸시오버 실행은 `POST /doc/ANAL {"Argument":{"TYPE":"Pushover"}}` (매뉴얼 'Perform Analysis' 예시).
매뉴얼에 없는 기능: 평가 단계(Pre/1st/2nd Eval.) 선택, Initialize/Update Pushover Hinge Properties,
Pushover Curve 대화상자(이력모델·Additional Step·설계스펙트럼 Ie·Draw·성능점) → 화면 자동조작(GUI PUSHOVER_HINGE / PUSHOVER_CURVE).

| 엔드포인트 | 결과 | 비고 |
| --- | --- | --- |
| GET /db/POGD | 확인 | 초기하중 DL×1·LL×0.25 (PERFORM_ANAL), bSHOWGRAPHAFTER=true |
| GET /db/POLC | 확인 | PO_X(+): DISP 제어, 절점 9999 DX 100mm, 100 step, 하중 Ex_PO |
| GET /db/PHGE | 확인 | 109개 (BEAM 67, TRUSS 36, P-SPRING 6) |
| GET /db/POGD-M1, /db/POLC-M1 | 404 | 매뉴얼의 새 형식(-M1)은 이 버전에 없음 |
| POST /post/TEXT (PO_DISP) | 확인 | STEP{FROM,TO,STEPS} 이 필수. 없으면 "Wrong Field" + 메시지 창 "DTO_TEXT_REQUEST.STEP 데이터가 존재하지 않습니다". 넣으면 100행 |
| POST /doc/ANAL (TYPE Pushover) | 확인 | 4~7초. Seismic Perform. 성능평가 결과(Pushover Curve·성능점)까지 생김 |
| GUI PUSHOVER_HINGE / PUSHOVER_CURVE | 확인 | 아래 검증 실행 참고 |

- MGT 내보내기에는 푸시오버 블록(*PUSHOVER-CTRL 등)이 나오지 않았다 (API 로는 POGD·POLC·PHGE 가 읽힘)

### 검증 실행 (2026-12-09, GEN NX 2026, `pushover run --verify-endpoints`)

| run | 결과 |
| --- | --- |
| 20261209-145802 | 구조해석(API) 성공. Pushover 탭에 평가 단계 드롭다운 없음 → 멈춤. 기존 좌표 (873,40) 은 Seismic Perform. 탭 |
| 20261209-150002 | Seismic Perform. 탭 열림. Evaluation Type 이 "Linear Eval." 이라 기존 이미지(Pre/1st/2nd Eval.)와 안 맞아 멈춤. 목록 = Linear Eval. / m-Factor / Pushover |
| 20261209-150801 | 평가 단계·힌지 초기화(화면)·푸시오버 해석(API) 성공. API 해석 뒤 자동으로 뜨는 일반 Pushover Curve 창(FEMA440/EC8, 성능점·설계스펙트럼 꺼짐)을 성능평가 창으로 잘못 알아봐 멈춤. 창을 닫자 Seismic Perform. > Pushover Curve 로 성능평가 창이 열리고 성능점이 있었음 |
| **20261209-151418** | **7단계 모두 성공 (55초)**. 해석 3회 API(3.8·4.5·7.3초), 화면: 힌지 초기화 → 성능곡선(Strength Degrading 이미 선택, 추가 Step 1건 삭제, Ie 1.0, Draw, OK) → 힌지 갱신 → 성능곡선(Ie 1.0, Draw). 최종 성능점 Step 15, V 1062 kN, D 15.2 mm (final_screen.png). PO_DISP 100행 |

- Ie 는 1.0 만 시험했다 (계획 재현주기 1000년). 1.2·1.5 입력이 실제 값으로 바뀌는지는 1400·2400년으로 한 번 확인 필요
- 실행 후 모델은 저장되지 않은 상태(제목 *)
