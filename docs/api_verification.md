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
| PUT /db/EIGV | 미시험 | 본문 `{"Assign": {"1": {TYPE, iFREQ, bMINMAX, bSTRUM}}}` (GET 응답과 같은 구조) |
| POST /db/SPFC | **확인** (12/3) | run 20261203-105704. 스펙트럼 함수(159점) 생성 → HTTP 201, 재조회 전 필드 일치. 0.11초 |
| PUT /db/SPFC | 미시험 | GET 응답과 같은 구조. MGT 변환 결과가 실측 모델과 전 필드 일치(합성 1차 MGT 기준) |
| POST /db/SPLC | **확인** (12/3) | run 20261203-110409. 하중케이스 4개 생성, 각 0.11~0.14초, 재조회 전 필드 일치 |
| PUT /db/SPLC | 미시험 | MGT 변환 결과가 실측 모델과 전 필드 일치(실제 Spectrum.txt 기준) |

- 실제 1차 Spectrum.txt(2026-12-03)가 변환기 시험용 재구성 파일과 바이트 단위로 동일 → 변환기 검증 완료 (tests/fixtures/mgt/Spectrum_stage1_real_20261203.txt)
- 1차·2차 적용 후 모델의 EIGV·SPFC·SPLC 가 12/2 원래 모델(tests/fixtures/genx_20261202)과 전 필드 일치 → 지워졌던 해석 조건을 API 로 완전히 복원
- 비어 있는 항목을 GET 하면 `{"message": ""}` 가 온다 (레코드 없음으로 처리)

검증 방법: `p3_apply_mgt.bat` (= `apply-mgt --interactive --verify-endpoints`). 적용 후 GET 재확인이 모두 통과하면 verified 로 바꾼다.

## 남은 L0 시험

- 키 오류: 환경변수를 틀린 값으로 바꾸고 `midas status` → 응답 원문 기록

## 관찰 사항

- 결과 표가 `{"message": ""}`(빈 응답)로 오는 경우: 해석 조건(고유치·스펙트럼 하중케이스)이 없는 모델로 해석했을 때 (2026-12-02). 해석 계획 단계에서 경고하도록 반영

- SPFC 의 `VAL.R_` 와 aFUNC 값(이미 IE/R 반영)의 관계: R=1 이라 이중 적용 여부를 판별할 수 없음 (협의 #17). R≠1 시험 모델로 확인 필요
- 모델 지문은 현재 UNIT+STOR 해시. 하중·스펙트럼 변경은 감지하지 못하므로 P3 에서 대상 엔드포인트를 확장
