#!/usr/bin/env python3
"""스킬 '상세 수치' 줄 만들기 (게임에서 설명을 펼치면 본문 아래에 나오는 추가 설명).

원문: lol.stringtable.json 의 spell_<스킬>_tooltipextendedbelowline
사용자가 정한 범위(2026-12-23): 소환수 능력치, 치명타·적중 시 효과, 최소·최대치와 조건(수치 있는 문장)만.
제외: 미니언·정글 몬스터·구조물 관련, 사용 규칙·판정, 용어 설명.
문장 단위로 고르고, 수치를 하나라도 해석하지 못한 문장은 뺀다. 결과는 스킬 항목의 "x"(HTML)에 담음.
build_data.py에서 skill_calc.enrich 뒤에 enrich(skill_out, clean, fmt_value)로 호출.
"""
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import item_calc as ic    # noqa: E402
import skill_calc as sc   # noqa: E402

UNIT = re.compile(r"미니언|몬스터|정글|구조물|포탑|챔피언이 아닌|챔피언 이외")
EFFECT = re.compile(r"치명타|적중 시 (?:발동 )?효과|공격 시 효과|생명력 흡수")
SUMMON = re.compile(r"능력치:|안개 마녀")
PET = re.compile(r"체력과 .*공격력을 가진")   # 벨베스 공허 빨판상어 (소환수 능력치)
# 수치가 있어도 사용 규칙·판정이거나 앞 문장 없이는 뜻이 통하지 않는 문장
RULE = re.compile(r"안에 취소하면|저절로 사라지는|초 후 끝납니다|쌓이지 않습니다|자동으로|도착 지점|모습을 드러냅니다|적의 위치를"
                  r"|방해를 받으면|안에 공격하지 않으면|효과를 유지하려면|지면에 남습니다|재사용 가능 시간이|스킬이 취소되며|평상시 워윅"
                  r"|통한 타격으로는|^또한|^중첩을 1 얻|^2연속 공격 중첩을|페트리사이트 폭발을 1회|침묵 및 공격 불가|^\S+ 둔화합니다|밀착 상태일 경우"
                  r"|별가루 1개|중첩을 1 얻습니다")
TAG = re.compile(r"<[^>]+>")
VAR = re.compile(r"@(?:spell\.([A-Za-z0-9_]+):)?([A-Za-z0-9_{}]+(?:\*-?[\d.]+)?)(?:\.\d+)?@")


class XSpell(sc.Spell):
    """계산식을 1레벨·18레벨 값으로 각각 풀어 '1275~4000(레벨에 따라) (+ 50% 주문력)' 꼴로 만듦.
    치명타 피해량(능력치 9)은 챔피언 기본값(crit)으로 계산하고 used_crit에 표시"""
    def __init__(self, sp, rank, crit):
        super().__init__(sp, rank)
        self.crit, self.used_crit = crit, False

    def ev(self, p, lv):
        """조각 → (고정값, {능력치: 계수})"""
        t = p.get("__type")
        if t == "ByCharLevelInterpolationCalculationPart":
            return ic.lv_table(p)[lv - 1], {}
        if t in ("ByCharLevelBreakpointsCalculationPart", "ByCharLevelFormulaCalculationPart"):
            return ic.lv_table(p)[lv - 1], {}
        if t == "StatBySubPartCalculationPart":
            v, r = self.ev(p["mSubpart"], lv)
            if r:
                raise ic.Fail("nested stat")
            return self.ev({"__type": "StatByCoefficientCalculationPart", "mStat": p.get("mStat", 0),
                            "mStatFormula": p.get("mStatFormula"), "mCoefficient": v}, lv)
        if t in ("StatByCoefficientCalculationPart", "StatByNamedDataValueCalculationPart") and p.get("mStat") == 9:
            if p.get("mStatFormula") or not self.crit:
                raise ic.Fail("crit formula")
            self.used_crit = True
            return (self.value(p["mDataValue"]) if "mDataValue" in p else float(p.get("mCoefficient", 0))) * self.crit, {}
        if t == "SumOfSubPartsCalculationPart":
            return self.add([self.ev(q, lv) for q in p.get("mSubparts") or []])
        if t == "ProductOfSubPartsCalculationPart":
            (a, ra), (b, rb) = self.ev(p["mPart1"], lv), self.ev(p["mPart2"], lv)
            if ra and rb:
                raise ic.Fail("product")
            return a * b, {k: v * (b if ra else a) for k, v in (ra or rb).items()}
        v, r = self.part(p)
        if isinstance(v, tuple):
            raise ic.Fail("lv")
        d = {}
        for c, n in r:
            d[n] = d.get(n, 0) + c
        return v, d

    @staticmethod
    def add(xs):
        base, d = 0.0, {}
        for v, r in xs:
            base += v
            for k, c in r.items():
                d[k] = d.get(k, 0) + c
        return base, d

    def calc_at(self, c, lv):
        m = 1.0
        if c.get("mMultiplier"):
            m, r = self.ev(c["mMultiplier"], lv)
            if r:
                raise ic.Fail("mult stat")
        t = c.get("__type")
        if t == "GameCalculationModified":
            n = c.get("mModifiedGameCalculation", "")
            inner = self.calc.get(n) or self.calc.get(ic.fnv(n))
            if not inner:
                raise ic.Fail("modified")
            v, d = self.calc_at(inner, lv)
        elif t == "GameCalculation":
            v, d = self.add([self.ev(p, lv) for p in c.get("mFormulaParts") or []])
        else:
            raise ic.Fail(t)
        return v * m, {k: x * m for k, x in d.items()}

    def calc_text(self, c):
        prec, x = c.get("mPrecision"), c
        while x:   # 다른 계산식을 고쳐 쓰는 식은 안쪽 식의 표시 방식을 따름
            if x.get("mDisplayAsPercent"):
                return super().calc_text(c)
            prec = x.get("mPrecision", prec)
            n = x.get("mModifiedGameCalculation")
            x = n and (self.calc.get(n) or self.calc.get(ic.fnv(n)))
        all_lv = [self.calc_at(c, lv) for lv in range(1, 19)]

        def rng(tab, p):
            lo, hi = ic.num(tab[0], p), ic.num(tab[-1], p)
            return lo if max(tab) - min(tab) < 1e-9 else f"{lo}~{hi}{ic.mark(tab)}"
        bases = [v for v, _ in all_lv]
        head = rng(bases, prec)
        if "~" in head:
            head += "(레벨에 따라)"
        ra, a = all_lv[0][1], any(bases)
        tail = [(rng([r[k] * 100 for _, r in all_lv], 2), k) for k in ra]
        if not a and len(tail) == 1:
            return f"{tail[0][1]}의 {tail[0][0]}%"
        return " ".join(([head] if a or not tail else []) + [f"(+ {v}% {k})" for v, k in tail])


ONE = re.compile(r"^(\d[\d.]*) \(\+ ([\d.]+)% ([^()]+)\)$")


def merge(vals):
    """랭크마다 기본값·계수가 모두 다르면 '5 / 9 / 13 (+ 52 / 56 / 60% 공격력)' 꼴로 합침"""
    if len(set(vals)) > 1:
        ps = [ONE.match(re.sub(r"^([가-힣 ]+)의 ([\d.]+)%$", r"0 (+ \2% \1)", v)) for v in vals]
        if all(ps) and len({p[3] for p in ps}) == 1:
            c = [p[2] for p in ps]
            return f"{' / '.join(p[1] for p in ps)} (+ {c[0] if len(set(c)) == 1 else ' / '.join(c)}% {ps[0][3]})"
    return sc.merge(vals)


def plain(t):
    return re.sub(r"\s+", " ", TAG.sub("", re.sub(r"%i:[A-Za-z]+%", "", t))).strip()


def pick(tpl):
    """원문 → 남길 문장 목록"""
    lines = [x for x in re.split(r"<br\s*/?>", tpl) if plain(x)]
    if SUMMON.search(plain(tpl)) and "훔칠" not in tpl:   # 소환수 능력치 묶음: 줄 그대로
        i = next(i for i, x in enumerate(lines) if SUMMON.search(plain(x)))
        return [x for x in lines[i:] if "미니언" not in plain(x)], True
    out, kept = [], False
    for ln in lines:
        for s in re.split(r"(?<=[.])((?:</[A-Za-z]+>)*)\s+", ln):
            p = plain(s or "")
            if not p:
                continue
            if p[0] == "(":   # 괄호 보충 설명은 앞 문장을 따라감
                if kept:
                    out.append(s)
                continue
            kept = False
            if (UNIT.search(p) and not PET.search(re.sub(r"@.*?@", "", p))) or RULE.search(VAR.sub("1", p)):
                continue
            q = re.sub(r"\{\{.*?\}\}|\[.*?\]", "", p)
            if "@" in q or re.search(r"\d", q) or EFFECT.search(q):
                out.append(s)
                kept = True
    return out, False


def fill(s, sp, ranks, spells, crit, entries, clean, fmt_value):
    vals, crits = [], []

    def rep(m):
        src = sp
        if m.group(1):
            src = spells.get(m.group(1).lower())
            if not src:
                raise ic.Fail("other spell")
        objs = [XSpell(src, r, crit) for r in ranks]
        v = merge([o.token(m.group(2)) for o in objs])
        crits.extend(o.used_crit for o in objs)
        if m.string[m.end():m.end() + 1] == "%" and not re.fullmatch(r"[-\d./ ]+", v):
            raise ic.Fail("pct ratio")
        vals.append(v)
        return f"\u0001{len(vals) - 1}\u0002"

    t = re.sub(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}", lambda m: entries.get(m.group(1).lower(), m.group(0)), s)
    t = re.sub(r"%i:[A-Za-z]+%", "", t)
    t = VAR.sub(rep, t)
    if "@" in t or "{{" in t:
        raise ic.Fail("leftover " + plain(t)[:60])
    h = clean(t)
    h = re.sub("\u0001(\\d+)\u0002", lambda m: f'<span class="v">{fmt_value(vals[int(m.group(1))])}</span>', h)
    if "\u0001" in h or "?" in TAG.sub("", h):
        raise ic.Fail("broken")
    h = re.sub(r'([가-힣])(<span class="v)', r"\1 \2", h)
    h = re.sub(r"\s+([.,])", r"\1", h).strip()
    return h + (f' <span class="kl">(치명타 피해량 {ic.num(crit * 100)}% 기준)</span>' if any(crits) else "")


VSPAN = re.compile(r'<span class="v">((?:[^<]|<span class="k\w+">[^<]*</span>)*)</span>')
RANGE = re.compile("(\\d[\\d.]*)([~-])(-?\\d[\\d.]*)(?:\ue000([^\ue001]*)\ue001)?")


def level_tables(sp, crit):
    """스킬 하나의 모든 계산식·레벨별 조각에서 얻을 수 있는 1~18레벨 값 표"""
    tabs = []

    def walk(o, mult):
        if isinstance(o, dict):
            if str(o.get("__type", "")).startswith("ByCharLevel"):
                try:
                    t = ic.lv_table(o)
                    tabs.extend([x * m for x in t] for m in {1.0, mult})
                except (ic.Fail, KeyError, ValueError, TypeError):
                    pass
            for v in o.values():
                walk(v, mult)
        elif isinstance(o, list):
            for v in o:
                walk(v, mult)
    x = XSpell(sp, 1, crit)
    for c in (sp.get("mSpellCalculations") or {}).values():
        try:
            m = x.ev(c["mMultiplier"], 1)[0] if c.get("mMultiplier") else 1.0
        except Exception:
            m = 1.0
        walk(c, m)
        try:
            tabs.append([x.calc_at(c, lv)[0] for lv in range(1, 19)])
        except Exception:
            pass
    tabs += [[v * 100 for v in t] for t in tabs]
    return [t for t in tabs if max(t) - min(t) > 1e-9]


def find_table(a, b, groups):
    """'50-120 (레벨에 비례)'처럼 양 끝만 있는 값의 레벨별 표 찾기. 곡선이 갈리면 추측하지 않고 None"""
    near = lambda x, y: abs(x - y) <= max(0.011, abs(y) * 0.002)
    for tabs in groups:
        hit = [t for t in tabs if near(t[0], a) and near(t[-1], b)]
        if hit:
            return hit[0] if all(near(x, y) for t in hit for x, y in zip(t, hit[0])) else None
    return None


def attach(html, groups):
    """수치 칸마다 레벨별 값을 data-l 속성으로 옮김 (칸 안의 범위 순서대로 ';' 구분, 못 찾은 범위는 빈칸)"""
    def one(m):
        tabs = []

        def rg(r):
            if r[4] is not None:
                tabs.append(r[4])
            elif r[2] == "-" and "레벨" in m[1]:
                t = find_table(float(r[1]), float(r[3]), groups)
                tabs.append(",".join(f"{x:.6g}" for x in t) if t else "")
            else:
                tabs.append("")
            return r[1] + r[2] + r[3]
        inner = RANGE.sub(rg, m[1])
        for i, t in enumerate(tabs):   # 직선이면 양 끝 값만
            v = [float(x) for x in t.split(",")] if t else []
            if v and all(abs(v[0] + (v[-1] - v[0]) * k / 17 - x) < 1e-3 * max(1, abs(x)) for k, x in enumerate(v)):
                tabs[i] = f"{v[0]:g},{v[-1]:g}"
        return '<span class="v"' + (' data-l="' + ";".join(tabs) + '"' if any(tabs) else "") + f">{inner}</span>"
    return ic.MARK.sub("", VSPAN.sub(one, html))


def enrich(skill_out, clean, fmt_value, cache_dir=None, log=print):
    try:
        st = ic.fetch(ic.URL_STR, cache_dir, "lol.stringtable.ko.json")
    except Exception as ex:
        log(f"[skill_extra] 자료 받기 실패, 상세 수치 없이 진행: {ex}")
        return 0
    entries = st.get("entries", st)
    ids = list(skill_out)
    with ThreadPoolExecutor(8) as ex:
        bins = dict(zip(ids, ex.map(lambda c: sc.champ_bin(c, cache_dir), ids)))
    n = fails = 0
    for cid, sks in skill_out.items():
        b = bins.get(cid) or {}
        root = next((v for k, v in b.items() if k.endswith("/CharacterRecords/Root")), None)
        if not root:
            continue
        spells = {o["mScriptName"].lower(): o.get("mSpell") or {} for o in b.values()
                  if isinstance(o, dict) and o.get("mScriptName") and o.get("mSpell")}
        cm = root.get("critDamageMultiplier")
        crit = float(cm.get("baseValue", 0)) if isinstance(cm, dict) else float(cm or 0)
        paths = root.get("spells") or []
        for s in sks:
            s.pop("x", None)
            k = s.get("k")
            i = "QWER".find(k)
            path = root.get("mCharacterPassiveSpell") if k == "P" else paths[i] if 0 <= i < len(paths) else None
            obj = b.get(path) if path else None
            if not obj:
                continue
            tpl = entries.get(f"spell_{obj.get('mScriptName', '').lower()}_tooltipextendedbelowline")
            if not tpl:
                continue
            ranks = [1] if k == "P" else list(range(1, (s.get("mr") or (3 if k == "R" else 5)) + 1))
            keep, summon = pick(tpl)
            res = []
            for t in keep:
                try:
                    res.append(fill(t, obj.get("mSpell") or {}, ranks, spells, crit, entries, clean, fmt_value))
                except (ic.Fail, TypeError, KeyError, ValueError, IndexError, ZeroDivisionError, AttributeError) as ex:
                    fails += 1
                    log(f"[skill_extra] 제외 {cid} {k}: {ex!r} | {plain(t)[:90]}")
            if summon and len(res) < 2:
                res = []
            if res:
                s["x"] = "<br>".join(res)
                n += 1
        alls = [t for o in spells.values() for t in level_tables(o, crit)]
        for s in sks:
            i = "QWER".find(s.get("k"))
            path = root.get("mCharacterPassiveSpell") if s.get("k") == "P" else paths[i] if 0 <= i < len(paths) else None
            tags = ((b.get(path) or {}).get("mSpell") or {}).get("mSpellTags") or [] if path else []
            s.pop("cc", None)
            s.pop("nh", None)
            if i >= 0 and {"Trait_ImmobilizingCCSpell", "Trait_ImmobilizingCCAbility"} & set(tags):
                s["cc"] = 1   # 이동 불가 효과 스킬 (게임 공식 분류, 제국의 명령 대상)
            if i >= 0 and "Trait_NotBenefitFromHaste" in tags:
                s["nh"] = 1   # 스킬 가속이 적용되지 않는 스킬
            own = level_tables((b.get(path) or {}).get("mSpell") or {}, crit) if path else []
            for f in ("tt", "x"):
                if s.get(f):
                    s[f] = attach(s[f], [own, alls])
    log(f"[skill_extra] 상세 수치 {n}개 스킬, 해석 못 해 뺀 문장 {fails}개")
    return n
