"""Prueba del reparto de lecturas con días inventados de muchos y de pocos partidos."""
import sys, os, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plan as A, fuentes as F
T = lambda d, h, m=0: dt.datetime(2027, 1, d, h, m, tzinfo=F.MADRID)
P = lambda liga, l, v, t, gid="fut": {"liga": liga, "local": l, "visit": v, "hora": t, "gid": gid, "imp": {"LaLiga": 9, "Premier League": 9, "Serie A": 8, "Champions League": 10}.get(liga, 2)}
C = {"fut": 3, "uefa": 2, "menores": 1}
sabado = [P("LaLiga", "Elche", "Getafe", T(16, 14)), P("LaLiga", "Real Madrid", "Barcelona", T(16, 21)), P("Premier League", "Leeds", "Hull", T(16, 16)),
          P("Premier League", "Liverpool", "Arsenal", T(16, 18, 30)), P("Serie A", "Inter", "Milan", T(16, 20, 45)), P("Liga boliviana", "Bolivar", "Aurora", T(17, 1), "menores")]
champions = [P("Champions League", "Real Madrid", "Bayern Munich", T(20, 21), "uefa"), P("Champions League", "Benfica", "Arsenal", T(20, 21), "uefa")]
flojo = [P("Liga boliviana", "Bolivar", "Aurora", T(19, 1), "menores")]
def dia(ps, d, quedan, lee=9):
    a = T(d, lee); c = A.presupuesto(quedan, ps, a)
    pl = A.planifica(ps, C, {g: a for g in C}, a, c)
    gasto = sum(C[x["gid"]] for x in pl if x["gid"])
    assert gasto <= c and all(a < dt.datetime.fromisoformat(x["hora"]) and x["hora"][11:16] in ("12:20", "15:20", "19:20") for x in pl), (gasto, c, pl)
    print(d, "presupuesto", c, "gasto", gasto, [(x["hora"][11:16], x["gid"], x["por"], x["n"]) for x in pl])
    return pl
s, ch, fl = dia(sabado, 16, 130), dia(champions, 20, 90), dia(flojo, 18, 100)
assert any("Real Madrid" in x["por"] or "Inter" in x["por"] for x in s) and any(x["gid"] == "uefa" and x["hora"][11:16] == "19:20" for x in ch)
# ningún partido se lee después de empezar: Real Madrid – Barcelona a las 21:00 y el de las 14:00 tienen su pasada antes
assert any(x["hora"][11:16] == "19:20" for x in s) and not [x for x in A.planifica([P("LaLiga", "Real Madrid", "Barcelona", T(16, 12, 30))], C, {}, T(16, 9), 50) if x["gid"]]
assert not [x for x in fl if x["gid"]]
assert dia(sabado, 16, 5) and not [x for x in dia(sabado, 16, 5) if x["gid"]]   # sin cupo no se gasta
e = {"dia": "2027-01-16", "plan": s}
assert A.toca(e, T(16, 9, 30)) == [] and A.toca(e, T(16, 23, 30)) == s and A.toca(e, T(17, 7)) == s and A.toca(e, T(17, 8)) == "todo"
for x in s: x["hecha"] = True
assert A.toca(e, T(16, 23, 30)) == []
# un mes entero de 250 consultas: lectura completa cada mañana y lo que diga el plan
q = 250
for d in range(1, 32):
    ps = [{**p, "hora": p["hora"].replace(day=d) + dt.timedelta(days=p["hora"].hour < 6)} for p in (sabado if dt.date(2027, 1, d).weekday() > 4 else champions if dt.date(2027, 1, d).weekday() in (1, 2) else flojo)]
    q -= sum(C[g] for g in {p["gid"] for p in ps} if q >= C[g])
    pl = A.planifica(ps, C, {g: T(d, 9) for g in C}, T(d, 9), A.presupuesto(q, ps, T(d, 9)))
    q -= sum(C[x["gid"]] for x in pl if x["gid"]); assert q >= 0
print("bien, sobran", q)
