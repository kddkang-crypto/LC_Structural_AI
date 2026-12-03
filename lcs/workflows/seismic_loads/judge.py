"""지진하중 업무의 공학 판정. 기존 엑셀 VBA·수식과 같은 규칙을 Python 으로 옮긴 것.

검증: tests/fixtures/baseline_20261202_excel.json (기존 프로그램 1회 실행본)과 값 비교.
기준이 바뀌면 docs/decisions.md 와 함께 수정한다.
"""
from __future__ import annotations

MASS_TARGET = 90.0          # 협의 #1: X·Y·비틀림 모두 누적 90% 이상 (2026-12-02 결정)
HIGHER_MODE_RATIO = 1.30    # 고차모드_판정 VBA: Ratio > 130% 이면 고차모드
                            # 근거: 해설서 3.6.1 / 3.3 그림 1 (협의 #6, 2026-12-02)
                            # 경계: 정확히 1.30 은 저차모드 (> 만 고차모드, 결정 #6-1, 2026-12-03)
# 협의 #19 (2026-12-02) 평가절차 선택 (추후 구현):
#   ① 고차모드 아님 → 비선형정적절차
#   ② 고차모드 + 선형동적절차 적용 가능 → 선형동적절차만
#   ③ 둘 다 불가 → 비선형정적절차(다축가진 미반영) + 선형동적절차(m×1.33)
#   선형동적절차 적용 불가 = [DCR > min(3.0, m)] AND [약층 비정형 또는 비틀림 비정형] (해설서 3.5.1)
#   비정형 검토 = KDS 41 17 00 대체 방법 (약층: 직상층 횡강도 80% 미만, 비틀림: 최대 층변위 > 평균 1.2배)
#   후보 결과 표 (MIDAS JSON 매뉴얼 Story Result Table 목록에 있음, 표 이름·형식 미검증):
#     Capacity Irregularity Check (Weak Story), Torsional Irregularity Check
#   참고: docs/reference/LDP_guideline_2026_summary.md
EIGEN_RETRY = list(range(50, 501, 50))   # 협의 #2: 50 → 100 → … → 500 (2026-12-02 결정)


def judge_mass_participation(modal: dict, eigen_modes: int) -> dict:
    """세 방향 누적 질량참여율 판정과 다음 Eigen 개수 제안."""
    s = modal["summary"]
    short = {d: v["total_sum"] for d, v in s.items() if v["total_sum"] is None or v["total_sum"] < MASS_TARGET}
    nxt = next((n for n in EIGEN_RETRY if n > eigen_modes), None)
    return {"target_pct": MASS_TARGET, "eigen_modes": eigen_modes, "ok": not short,
            "short_directions": short, "min_total_sum": modal.get("min_total_sum"),
            "next_eigen_modes": None if not short else nxt,
            "stop": bool(short) and nxt is None}


def judge_higher_mode(shear: dict, stories_top_down: list[dict]) -> list[dict]:
    """고차모드_판정 VBA 재현.

    - 대상 층: Story 표(위층부터)에서 레벨이 0 보다 큰 층의 수를 c 라 할 때, 두 번째 층부터 c 개
      (VBA: wsA.Range("B1").Offset(b), b = 1..c). 즉 최상층은 제외하고 레벨 0 인 층(1F)까지 포함.
    - X: Rx(RS) 의 X 층전단력(X(s)) ÷ Rx_PO(RS) 의 X 층전단력,  Y: Ry(RS) Y(s) ÷ Ry_PO(RS) Y(s)
    - Ratio > 1.30 → "고차모드", 아니면 "저차모드". 분자가 0 이면 Ratio 0.
    """
    c = sum(1 for s in stories_top_down if s["level"] > 0)
    targets = [s["name"] for s in stories_top_down[1:1 + c]]

    def val(case, story, key):
        for r in shear["rows"]:
            if r["case"].upper() == case.upper() and r["story"] == story:
                return r[key]
        return None

    out = []
    for st in targets:
        x90, x1 = val("Rx(RS)", st, "x_s"), val("Rx_PO(RS)", st, "x_s")
        y90, y1 = val("Ry(RS)", st, "y_s"), val("Ry_PO(RS)", st, "y_s")
        xr = 0 if not x90 else x90 / x1
        yr = 0 if not y90 else y90 / y1
        out.append({"story": st, "x_90": x90, "x_1st": x1, "x_ratio": xr,
                    "x_judge": "고차모드" if xr > HIGHER_MODE_RATIO else "저차모드",
                    "y_90": y90, "y_1st": y1, "y_ratio": yr,
                    "y_judge": "고차모드" if yr > HIGHER_MODE_RATIO else "저차모드"})
    return out
