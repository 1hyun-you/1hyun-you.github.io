#!/usr/bin/env python3
"""능력치 계산용 아이템·룬 고유 효과 값 (중첩 효과는 최대 중첩 기준).

아이템: 게임 원본 자료(items.cdtb.bin.json) 수치 → data.json 아이템의 "fx"
룬: 공식 설명문(ld)에서 수치 추출 → data.json 룬의 "fx"
앱 index.html의 calcStats가 사용. 패치로 수치가 바뀌면 자동 반영, 형식이 바뀌어 못 읽으면 missing으로 보고.

fx 키
  ah 스킬 가속 / uh 궁극기 가속 / bh 기본 스킬 가속 / ih 이동 불가 효과 스킬 가속 / ahL [[레벨, 가속]…]
  ahBad [기본값, 추가 공격력 계수(근접), (원거리)] / mp 마나 / apBmp·hpBmp 추가 마나 계수 / adMp 최대 마나 계수
  adBhp 추가 체력 계수 / adBase 기본 공격력 계수 / hpIt 아이템 체력 계수 / apRegen 기본 마나 재생 100%당 주문력
  apMul 총 주문력 증가율 / ap 주문력 / crit 치명타 확률 / critBhp [추가 체력 100당 %, 최대 %] / msPct 이동 속도 % / ms 이동 속도 / msAmp 추가 이동 속도 증폭 % / msSelf 증폭되지 않는 이동 속도 %
  hp 체력 / hpPct 최대 체력 % / res 방어력·마법 저항력 / resPct 방어력·마법 저항력 % / as 공격 속도 % / ls 생명력 흡수 % / jack [가속, 5종, 10종]
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import item_calc as ic   # noqa: E402

MANA = {"3003": "3040", "3004": "3042", "3119": "3121", "2526": "2530"}   # 최대 중첩 시 변하는 아이템


def r4(x):
    return round(float(x), 4)


def item_fx(iid, b):
    raw = lambda i: b[f"Items/{i}"]
    val = lambda i, n: ic.Item(raw(i)).value(n)

    def coef(i, name):
        o = ic.Item(raw(i))
        c = o.calc.get(name) or o.calc[ic.fnv(name)]
        base, k = 0.0, 0.0
        for p in c["mFormulaParts"]:
            if p["__type"] == "NumberCalculationPart":
                base += p["mNumber"]
            else:
                k += p["mCoefficient"]
        return base, k
    if iid in ("3118", "3050", "2512", "3073"):
        return {"uh": r4(val(iid, "UltimateHaste"))}
    if iid == "3161":
        return {"bh": r4(val(iid, "AHBase"))}
    if iid == "4005":
        return {"ih": r4(val(iid, "ImmobilizingAbilityAH"))}
    if iid == "2517":
        m, r = coef(iid, "HasteFromADMelee"), coef(iid, "HasteFromADRanged")
        return {"ahBad": [r4(m[0]), r4(m[1]), r4(r[1])]}
    if iid == "3039":
        return {"critBhp": [r4(val(iid, "BonusCritPerHundred") * 100), r4(val(iid, "BonusCritCap") * 100)]}
    if iid in MANA:   # 변신 후 마나 + 비례 효과
        up = MANA[iid]
        fx = {"mp": r4(raw(up)["flatMPPoolMod"] - raw(iid)["flatMPPoolMod"])}
        if iid == "3003":
            fx["apBmp"] = r4(coef(up, "BonusAPCalc")[1])
        elif iid == "3004":
            fx["adMp"] = r4(coef(up, "BonusADFromMana")[1])
        elif iid == "3119":
            fx["hpBmp"] = r4(coef(up, "BonusHPFromMana")[1])
        return fx
    if iid == "3070":
        return {"mp": r4(val("3003", "MaxMana"))}
    if iid == "2501":
        return {"adBhp": r4(val(iid, "HPToADPercentage"))}
    if iid == "3053":
        return {"adBase": r4(val(iid, "ADtoAD"))}
    if iid == "6621":
        return {"apRegen": r4(val(iid, "APPerManaRegen"))}
    if iid == "3083":
        return {"hpIt": r4(val(iid, "HPAmp"))}
    if iid in ("3041", "1082"):
        fx = {"ap": r4(val(iid, "MaxGloryStacks") * val(iid, "APPerGlory"))}
        if iid == "3041":
            fx["msPct"] = r4(val(iid, "MoveSpeedMod") * 100)
        return fx
    if iid == "3089":
        return {"apMul": r4(val(iid, "APAmp"))}
    if iid == "3032":
        return {"crit": r4(val(iid, "CritMax"))}
    return None


ITEMS = ["3118", "3050", "2512", "3073", "3161", "4005", "2517", "3039", *MANA, "3070", "2501", "3053", "6621", "3083", "3041", "1082", "3032", "3089"]
N = r"\s*\+?\s*([\d.]+)\s*"


def rune_fx(rid, t):
    def f(p):
        m = re.search(p, t)
        if not m:
            raise ic.Fail(p)
        return [float(x) for x in m.groups()]
    if rid == "8106":
        a, b = f(rf"스킬 가속이{N}, 추가로 현상금 사냥꾼 중첩 1회당{N}증가")
        return {"uh": a + 5 * b}
    if rid == "9105":
        a, n = f(rf"중첩당 기본 스킬 가속이{N}증가.*최대 전설 중첩 횟수:{N}")
        return {"bh": a * n}
    if rid == "8210":
        a, b, c, d = f(rf"(\d+)레벨: 스킬 가속{N}(\d+)레벨: 스킬 가속{N}")
        return {"ahL": [[a, b], [c, d]]}
    if rid == "8316":
        a, b, c = f(rf"스킬 가속이{N}증가합니다.*각각{N}또는{N}의 추가 적응형")
        return {"jack": [a, b, c]}
    if rid == "8226":
        return {"mp": f(rf"최대 마나량:{N}\)")[0]}
    if rid == "8451":
        n, a, m, p = f(rf"미니언이{N}마리 죽을 때마다.*영구적으로{N}씩.*미니언을{N}마리 흡수하면 최대 체력이 추가로{N}%")
        return {"hp": m // n * a, "hpPct": p}
    if rid == "8429":
        a, p = f(rf"방어력{N}및 마법 저항력.*마법 저항력{N}% 증가")
        return {"res": a, "resPct": p}
    if rid == "9104":
        a, b, n = f(rf"공격 속도가{N}% 증가하며 전설 중첩당{N}%.*횟수:{N}")
        return {"as": a + b * n}
    if rid == "9103":
        a, n, h = f(rf"생명력 흡수가{N}% 증가.*횟수:{N}.*최대 체력이{N}증가")
        return {"ls": r4(a * n), "hp": h}
    if rid == "8234":
        a, b = f(rf"추가 이동 속도 효과가{N}% 증가하고 이동 속도를{N}% 추가로")
        return {"msAmp": a, "msSelf": b}
    if rid == "8304":
        return {"ms": f(rf"신발 아이템으로 이동 속도가{N}증가")[0]}
    if rid == "8345":
        end, per, h = f(rf"시작 후{N}분까지{N}분마다.*최대 체력이 영구히{N}증가")
        return {"hp": end // per * h}
    return None


RUNES = ["8106", "9105", "8210", "8316", "8226", "8451", "8429", "9104", "9103", "8234", "8304", "8345"]


def enrich(items, runes, cache_dir=None, log=print):
    """각 아이템·룬에 fx를 넣고, 값을 못 읽은 것의 이름 목록을 반환"""
    miss = []
    try:
        b = ic.fetch(ic.URL_BIN, cache_dir, "items.cdtb.bin.json")
    except Exception as ex:
        b = None
        log(f"[effects] 아이템 자료 받기 실패: {ex}")
    err = (ic.Fail, KeyError, TypeError, ValueError, IndexError)
    for i in ITEMS:
        if i not in items:
            continue
        try:
            items[i]["fx"] = item_fx(i, b)
        except err as ex:
            miss.append(items[i]["n"])
            log(f"[effects] {items[i]['n']}: {ex!r}")
    for i in RUNES:
        if i not in runes:
            continue
        t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", runes[i].get("ld") or runes[i].get("d") or ""))
        try:
            runes[i]["fx"] = rune_fx(i, t)
        except err as ex:
            miss.append(runes[i]["n"])
            log(f"[effects] {runes[i]['n']}: {ex!r}")
    return miss
