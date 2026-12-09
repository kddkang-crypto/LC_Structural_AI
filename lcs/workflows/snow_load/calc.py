"""설하중 계산 — KDS 41 12 00 (건축물 설계하중) 4장 설하중.

입력은 기본지상설하중 Sg (MIDAS [KDS] Ground Snow Load Map 에서 사용자가 찾음, 협의 #25)와 지붕 조건.
MIDAS·엑셀과 무관한 순수 계산이다. 결과의 steps 에 조항·식·값을 남겨 손계산과 대조할 수 있게 한다.

원문에서 그림으로만 주어진 값(그림 4.4-1 경사도계수 꺾임점, 그림 4.6-2 몰림적설 깊이)은
그림에 적힌 식·눈금에서 읽은 값이다 — docs/snow_load_draft.md 의 '해석' 항목 참고.
"""
from __future__ import annotations

import math

from lcs.midas.errors import LcsError


class SnowInputError(LcsError):
    code = "SNOW_INPUT_INVALID"


CB = 0.7                                     # 4.3.1 기본지붕설하중계수
SG_MIN = 0.5                                 # 4.2.1(3) 최소 지상설하중
EXPOSURE = {"A": 0.8, "B": 0.9, "C": 1.0, "D": 1.1, "E": 1.2}   # 표 4.3-1
EXPOSURE_TEXT = {
    "A": "모든 면이 바람막이 없이 노출, 거센 바람",
    "B": "약간의 바람막이, 거센 바람",
    "C": "주변환경에 의한 설하중 감소를 기대할 수 없음",
    "D": "바람 영향 적음 / 주변환경에 의한 바람막이",
    "E": "바람 영향 거의 없는 조밀한 침엽수 숲",
}
THERMAL = {True: 1.0, False: 1.2}            # 표 4.3-2 난방 / 비난방
IMPORTANCE = {"특": 1.2, "1": 1.1, "2": 1.0, "3": 0.8}          # 표 4.3-3
ROOFS = ("flat", "gable", "curved", "sawtooth")
ROOF_TEXT = {"flat": "평지붕", "gable": "경사(박공)지붕", "curved": "곡면지붕", "sawtooth": "절판·원통·톱날 연속지붕"}
# 그림 4.4-1: (Cs = 1 인 최대 경사, Cs = 0 인 경사). 사이는 직선
CS_BREAKS = {(True, True): (0.0, 70.0), (True, False): (30.0, 70.0),     # (난방, 미끄러움)
             (False, True): (15.0, 70.0), (False, False): (45.0, 70.0)}
HD_COEF = 0.42                               # 그림 4.6-2 hd = 0.42·∛lu·⁴√(Sg+0.48) − 0.46
LU_MIN = 7.5                                 # 그림 4.6-2 lu < 7.5m 이면 7.5m
PARAPET_LU_MAX = 15.0                        # 4.6.2(2)
RAIN_ON_SNOW = 0.25                          # 4.7.1


def _r(v: float, n: int = 4) -> float:
    return round(v, n)


def slope_factor(slope: float, heated: bool, slippery: bool) -> float:
    """그림 4.4-1 지붕경사도계수 Cs."""
    a, b = CS_BREAKS[(heated, slippery)]
    if slope <= a:
        return 1.0
    if slope >= b:
        return 0.0
    return (b - slope) / (b - a)


def snow_density(sg: float) -> float:
    """식 (4.5-1) 눈의 단위중량 γ = 0.43·Sg + 2.2 ≤ 4.7 kN/m³."""
    return min(0.43 * sg + 2.2, 4.7)


def drift_depth(lu: float, sg: float) -> float:
    """그림 4.6-2 몰림적설 깊이 hd (m). lu < 7.5m 이면 7.5m."""
    lu = max(lu, LU_MIN)
    return max(HD_COEF * lu ** (1 / 3) * (sg + 0.48) ** 0.25 - 0.46, 0.0)


def _need(d: dict, key: str, what: str):
    v = d.get(key)
    if v is None:
        raise SnowInputError(f"{what} 값이 필요합니다 ({key})", {"key": key})
    return float(v)


def calculate(inp: dict) -> dict:
    """inp 키:
      sg (kN/m²), mountain (고지대·산간: Sg ≤ 3.0 이면 ×1.5), exposure A~E, deciduous (낙엽수 장애물 −0.1),
      heated (난방 True / 비난방 False), importance 특/1/2/3, roof flat/gable/curved/sawtooth,
      slope (도, 경사지붕 경사 / 곡면지붕 등가경사), eave_slope (곡면지붕 처마 접선경사), slippery,
      eave_adjacent (곡면: 처마 0.9m 이내 지면·다른 지붕 인접, 4.5.2(3)),
      eave_to_ridge (처마~용마루 수평거리 m, 비 추가하중 판정), roof_live (점유·사용하지 않는 지붕 활하중, 기본 1.0),
      valley_rise (톱날 지붕: 지붕골~지붕마루 높이차 m, 지붕골 불균형하중 상한),
      drift: {upper_length lu, height_diff (낮은 지붕면~높은 지붕면 m), low_length, separation s},
      parapet: {height, lu}, sliding: {upper_slope, upper_width, upper_heated, separation}
    """
    steps: list[dict] = []
    notes: list[str] = []

    def step(clause: str, item: str, formula: str, value, unit: str = ""):
        steps.append({"clause": clause, "item": item, "formula": formula,
                      "value": _r(value) if isinstance(value, float) else value, "unit": unit})

    # --- 지상설하중 ---
    sg_in = _need(inp, "sg", "기본지상설하중 Sg")
    if sg_in <= 0:
        raise SnowInputError("Sg 는 0 보다 커야 합니다", {"sg": sg_in})
    sg = sg_in
    if inp.get("mountain") and sg_in <= 3.0:
        sg = 1.5 * sg_in
        step("4.2.1(1)", "고지대·산간 할증", f"1.5 × {sg_in:g}", sg, "kN/m²")
    elif inp.get("mountain"):
        notes.append("Sg > 3.0 kN/m² 라 고지대·산간 1.5배 할증 대상이 아닙니다 (4.2.1(1))")
    if sg < SG_MIN:
        step("4.2.1(3)", "최소 지상설하중", f"max({sg:g}, {SG_MIN})", SG_MIN, "kN/m²")
        sg = SG_MIN
    step("4.2", "지상설하중 Sg", "", sg, "kN/m²")

    # --- 계수 ---
    exp = str(inp.get("exposure") or "C").upper()
    if exp not in EXPOSURE:
        raise SnowInputError("노출계수 구분은 A~E 중 하나입니다", {"exposure": exp})
    ce = EXPOSURE[exp]
    if inp.get("deciduous"):
        ce = _r(ce - 0.1, 3)
        step("표 4.3-1 주(3)", "노출계수 Ce", f"{EXPOSURE[exp]} − 0.1 (낙엽수 장애물), 구분 {exp}", ce)
    else:
        step("표 4.3-1", "노출계수 Ce", f"구분 {exp}: {EXPOSURE_TEXT[exp]}", ce)
    heated = bool(inp.get("heated", True))
    ct = THERMAL[heated]
    step("표 4.3-2", "온도계수 Ct", "난방구조물" if heated else "비난방구조물", ct)
    imp = str(inp.get("importance") or "2")
    if imp not in IMPORTANCE:
        raise SnowInputError("중요도는 특/1/2/3 중 하나입니다", {"importance": imp})
    is_ = IMPORTANCE[imp]
    step("표 4.3-3", "중요도계수 Is", f"중요도 {imp}", is_)

    # --- 평지붕설하중 ---
    sf = CB * ce * ct * is_ * sg
    step("식 4.3-1", "평지붕설하중 Sf", f"{CB} × {ce} × {ct} × {is_} × {sg:g}", sf, "kN/m²")

    # --- 경사지붕설하중 ---
    roof = str(inp.get("roof") or "flat")
    if roof not in ROOFS:
        raise SnowInputError("지붕 형식은 flat/gable/curved/sawtooth 중 하나입니다", {"roof": roof})
    slope = float(inp.get("slope") or 0.0)
    if roof == "flat":
        if slope:
            notes.append(f"평지붕이라 입력한 경사 {slope:g}° 는 쓰지 않았습니다 (경사지붕이면 지붕 형식을 '경사' 로)")
        slope = 0.0
    slippery = bool(inp.get("slippery"))
    if roof == "sawtooth":
        cs = 1.0
        step("4.4.4", "경사도계수 Cs", "연속 절판·원통·톱날형: 경사도에 관계없이", cs)
    else:
        cs = slope_factor(slope, heated, slippery)
        a, b = CS_BREAKS[(heated, slippery)]
        step("그림 4.4-1", "경사도계수 Cs",
             f"{'난방' if heated else '비난방'}·{'미끄러운' if slippery else '미끄럽지 않은'} 표면, 경사 {slope:g}° "
             f"(Cs=1: ≤{a:g}°, Cs=0: ≥{b:g}°)", cs)
    ss = cs * sf
    step("식 4.4-1", "경사지붕설하중 Ss", f"{_r(cs)} × {_r(sf)}", ss, "kN/m²")

    # --- 비로 인한 추가하중 ---
    rain = 0.0
    w_er = inp.get("eave_to_ridge")
    if sg <= 1.0:
        limit = float(w_er) / 15.0 if w_er is not None else None
        if roof == "flat" or (limit is not None and slope <= limit):
            rain = RAIN_ON_SNOW
            step("4.7.1", "비로 인한 추가하중", f"Sg ≤ 1.0, 경사 {slope:g}° ≤ W/15"
                 + (f" = {_r(limit, 2)}°" if limit is not None else " (평지붕)"), rain, "kN/m²")
        elif limit is None:
            notes.append("Sg ≤ 1.0 지역: 처마~용마루 수평거리 W 를 넣으면 비 추가하중(경사 ≤ W/15°) 대상인지 판정합니다 (4.7.1)")

    # --- 완경사지붕 최소설하중 ---
    smin = None
    low_slope = (roof in ("flat", "gable", "sawtooth") and slope <= 15.0) or (roof == "curved" and slope < 10.0)
    if low_slope:
        roof_live = float(inp.get("roof_live") or 1.0)
        if sg <= 1.0:
            smin = is_ * sg
            formula = f"Sg ≤ 1.0: Is × Sg = {is_} × {sg:g}"
            if smin < roof_live:
                smin = 1.0
                formula += f" < 지붕 활하중 {roof_live:g} → 1.0"
        else:
            smin = 1.0 * is_
            formula = f"Sg > 1.0: 1.0 × Is = 1.0 × {is_}"
        step("4.3.5", "완경사지붕 최소설하중", formula, smin, "kN/m²")

    balanced = ss + rain
    design = max(balanced, smin) if smin is not None else balanced
    step("4.3~4.7", "설계 균형설하중", f"max(Ss + 비 {rain:g}, 최소 {smin if smin is not None else '-'})", design, "kN/m²")

    out = {"inputs": inp, "sg": _r(sg), "ce": ce, "ct": ct, "is": is_, "cs": _r(cs), "sf": _r(sf), "ss": _r(ss),
           "rain": rain, "min": _r(smin) if smin is not None else None, "balanced": _r(design),
           "roof": roof, "roof_text": ROOF_TEXT[roof]}

    # --- 불균형설하중 ---
    unb = None
    if roof == "gable":
        if slope <= 15.0 or slope > 70.0:
            step("4.5.1(1)", "불균형설하중", f"경사 {slope:g}° (≤15° 또는 >70°): 고려 안 함", "-")
        else:
            lee = 1.5 * ss / ce
            unb = {"windward": 0.0, "leeward": _r(lee)}
            step("4.5.1(2)", "불균형설하중 (바람 반대쪽 면)", f"1.5 × Ss / Ce = 1.5 × {_r(ss)} / {ce}", lee, "kN/m²")
            step("4.5.1(2)", "불균형설하중 (바람 부는 쪽 면)", "고려하지 않음", 0.0, "kN/m²")
    elif roof == "curved":
        eave = inp.get("eave_slope")
        if slope <= 10.0 or slope >= 60.0:
            step("4.5.2(1)", "불균형설하중", f"등가경사 {slope:g}° (≤10° 또는 ≥60°): 고려 안 함", "-")
        elif eave is None:
            raise SnowInputError("곡면지붕 불균형설하중에는 처마 접선경사(eave_slope)가 필요합니다", {})
        else:
            eave = float(eave)
            top = 2 * ss / ce
            pts = [{"at": "정점", "value": _r(0.5 * ss)}]
            if eave < 30:
                pts.append({"at": "처마", "value": _r(top)})
                case = "(a) 처마경사 < 30°"
            elif eave <= 70:
                pts += [{"at": "30° 지점", "value": _r(top)},
                        {"at": "처마", "value": _r(top * (1 - (eave - 30) / 40))}]
                case = "(b) 30° ≤ 처마경사 ≤ 70°"
            else:
                pts += [{"at": "30° 지점", "value": _r(top)}, {"at": "70° 지점", "value": 0.0}]
                case = "(c) 처마경사 > 70° (70° 넘는 부분은 설하중 없음)"
            if inp.get("eave_adjacent") and eave >= 30:   # 4.5.2(3): 30° 지점~처마 2·Ss/Ce 일정
                pts = [pts[0], {"at": "30° 지점", "value": _r(top)}, {"at": "처마", "value": _r(top)}]
                case += ", 처마 0.9m 이내 지면·지붕 인접 → 30°~처마 2·Ss/Ce 일정 (4.5.2(3))"
            unb = {"windward": 0.0, "leeward_points": pts}
            step("그림 4.5-2", "불균형설하중 (바람 반대쪽)", f"{case}: 정점 0.5·Ss, 30°지점 2·Ss/Ce = {_r(top)}",
                 " / ".join(f"{p['at']} {p['value']}" for p in pts), "kN/m²")
    elif roof == "sawtooth":
        valley = 2 * sf / ce
        formula = f"지붕마루 0.5·Sf = {_r(0.5 * sf)} → 지붕골 2·Sf/Ce = {_r(valley)}"
        rise = inp.get("valley_rise")
        gamma = snow_density(sg)
        if rise is not None:
            cap = 0.5 * sf + gamma * float(rise)   # 지붕골 적설면이 지붕마루 적설면보다 높지 않게
            if cap < valley:
                valley = cap
                formula += f", 적설면 제한 0.5·Sf + γ·h = {_r(cap)}"
        else:
            notes.append("톱날 지붕: 지붕골~지붕마루 높이차(valley_rise)를 넣으면 지붕골 하중을 적설면 높이로 제한합니다 (4.5.3(2))")
        unb = {"ridge": _r(0.5 * sf), "valley": _r(valley)}
        step("4.5.3", "불균형설하중", formula, valley, "kN/m²")
    else:
        step("4.5.1(1)", "불균형설하중", "평지붕: 고려 안 함", "-")
    out["unbalanced"] = unb

    # --- 부분재하 ---
    out["partial"] = _r(0.5 * design)
    step("4.5.4", "부분재하 (균형하중 반 제거)", f"0.5 × {_r(design)}", 0.5 * design, "kN/m²")

    # --- 내민처마 ---
    out["overhang"] = _r(2.0 * sf)
    step("4.6.4", "내민처마 설하중", f"2.0 × Sf = 2.0 × {_r(sf)}", 2.0 * sf, "kN/m²")

    gamma = snow_density(sg)
    step("식 4.5-1", "눈의 단위중량 γ", f"min(0.43 × {sg:g} + 2.2, 4.7)", gamma, "kN/m³")
    out["gamma"] = _r(gamma)

    # --- 몰림적설 ---
    out["drift"] = _drift(inp.get("drift"), sg_in, sg, gamma, design, step, notes, "낮은쪽 지붕") if inp.get("drift") else None
    if inp.get("parapet"):
        par = dict(inp["parapet"])
        par["height_diff"] = _need(par, "height", "파라펫 높이")
        lu = _need(par, "lu", "파라펫 길이 lu (돌출부~지붕모서리 최대 거리)")
        par["upper_length"] = min(lu, PARAPET_LU_MAX)
        if lu > PARAPET_LU_MAX:
            notes.append(f"파라펫 lu {lu:g}m → 최대 {PARAPET_LU_MAX:g}m 사용 (4.6.2(2))")
        out["parapet"] = _drift(par, sg_in, sg, gamma, design, step, notes, "파라펫", factor=0.5)
    else:
        out["parapet"] = None

    # --- 흘러내림 ---
    sl = inp.get("sliding")
    if sl:
        sep = float(sl.get("separation") or 0.0)
        width = _need(sl, "upper_width", "높은쪽 지붕 수평 폭")
        u_slope = _need(sl, "upper_slope", "높은쪽 지붕 경사")
        u_heated = bool(sl.get("upper_heated", heated))
        hc = (out["drift"] or {}).get("hc")
        if sep >= 6.0 or (hc is not None and sep >= hc):
            out["sliding"] = {"applied": False, "reason": f"수평 이격 {sep:g}m (≥ hc 또는 ≥ 6m)"}
            step("4.6.3(3)", "흘러내림 추가하중", f"이격 {sep:g}m: 고려 안 함", "-")
        else:
            cs_u = slope_factor(u_slope, u_heated, False)   # 표면상태에 관계없이 실선
            total = cs_u * sf * width
            out["sliding"] = {"applied": True, "cs_upper": _r(cs_u), "total_per_m": _r(total)}
            step("4.6.3(1)", "흘러내림 총 추가하중 (길이 1m 당)",
                 f"Cs(실선, {u_slope:g}°) × Sf × 폭 = {_r(cs_u)} × {_r(sf)} × {width:g}", total, "kN/m")
            notes.append("흘러내림 하중의 분포 폭은 KDS 에 정해져 있지 않습니다. 총량을 낮은쪽 지붕에 어떻게 나눌지 판단이 필요합니다")
    else:
        out["sliding"] = None

    # 4.1(1): 설하중이 지붕 최소 활하중보다 클 때 설하중 적용
    roof_live = float(inp.get("roof_live") or 1.0)
    snow_governs = design > roof_live
    out["roof_live"] = roof_live
    out["snow_governs"] = snow_governs
    step("4.1(1)", "지붕 활하중과 비교",
         f"설계 균형설하중 {_r(design)} {'>' if snow_governs else '≤'} 지붕 활하중 {roof_live:g}",
         "설하중 적용" if snow_governs else "지붕 활하중 지배 (설하중 ≤ 활하중)", "")
    out["steps"] = steps
    out["notes"] = notes
    out["standard"] = "KDS 41 12 00 4장 설하중"
    return out


def _drift(d: dict, sg_in: float, sg: float, gamma: float, balanced: float, step, notes: list,
           label: str, factor: float = 1.0) -> dict:
    """4.6.1 몰림적설 (factor 0.5 = 파라펫 4.6.2(2))."""
    if sg_in < 0.5:
        step("4.6.1.1", f"몰림적설 ({label})", "지상설하중 < 0.5: 고려 안 함", "-")
        return {"applied": False, "reason": "Sg < 0.5"}
    lu = _need(d, "upper_length", "바람 위쪽 지붕 길이 lu")
    h = _need(d, "height_diff", "지붕 높이차")
    sep = float(d.get("separation") or 0.0)
    if sep >= 6.0:
        step("4.6.1.3", f"몰림적설 ({label})", f"인접거리 {sep:g}m ≥ 6m: 고려 안 함", "-")
        return {"applied": False, "reason": "인접거리 ≥ 6m"}
    hb = balanced / gamma
    hc = h - hb
    step("그림 4.6-1", f"균형 적설깊이 hb ({label})", f"{_r(balanced)} / {_r(gamma)}", hb, "m")
    step("그림 4.6-1", f"hc ({label})", f"{h:g} − {_r(hb)}", hc, "m")
    if hb <= 0 or hc / hb < 0.2:
        step("4.6.1.2", f"몰림적설 ({label})", f"hc/hb = {_r(hc / hb if hb else 0)} < 0.2: 고려 안 함", "-")
        return {"applied": False, "reason": "hc/hb < 0.2", "hb": _r(hb), "hc": _r(hc)}
    hd0 = drift_depth(lu, sg) * factor
    lu_used = max(lu, LU_MIN)
    step("그림 4.6-2", f"몰림적설 깊이 hd ({label})",
         (f"{factor:g} × " if factor != 1 else "") + f"(0.42 × ∛{lu_used:g} × ⁴√({sg:g}+0.48) − 0.46)", hd0, "m")
    hd = min(hd0, hc)
    if hd < hd0:
        step("4.6.1.2", f"hd 상한 ({label})", f"min({_r(hd0)}, hc {_r(hc)})", hd, "m")
    w = 4 * hd
    low_len = d.get("low_length")
    if low_len is not None and w > float(low_len):
        w = float(low_len)
        notes.append(f"{label}: 몰림적설 폭 4·hd 가 낮은쪽 지붕 길이보다 커서 {w:g}m 로 제한 (4.6.1.2)")
    pd = hd * gamma
    adj = (6.0 - sep) / 6.0 if sep > 0 else 1.0
    step("4.6.1.2", f"몰림적설 폭 w ({label})", f"4 × {_r(hd)}", w, "m")
    step("4.6.1.2", f"최대 몰림적설 추가하중 ({label})", f"hd × γ = {_r(hd)} × {_r(gamma)}"
         + (f" × (6 − {sep:g})/6" if sep > 0 else ""), pd * adj, "kN/m²")
    return {"applied": True, "hb": _r(hb), "hc": _r(hc), "hd": _r(hd), "w": _r(w), "pd": _r(pd * adj),
            "separation_factor": _r(adj), "total_at_wall": _r(balanced + pd * adj)}


def to_markdown(r: dict) -> str:
    """계산서 형태 (run 폴더 snow.md)."""
    lines = [f"# 설하중 계산 ({r['standard']})", "", f"지붕: {r['roof_text']}", "",
             "| 조항 | 항목 | 식 | 값 | 단위 |", "| --- | --- | --- | --- | --- |"]
    for s in r["steps"]:
        lines.append(f"| {s['clause']} | {s['item']} | {s['formula']} | {s['value']} | {s['unit']} |")
    if r["notes"]:
        lines += ["", "## 참고"] + [f"- {n}" for n in r["notes"]]
    return "\n".join(lines) + "\n"
