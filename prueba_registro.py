"""Comprueba el seguimiento de aciertos sin red. Uso: python3 -I prueba_registro.py"""
import sys, os, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import registro as R, fuentes as F

est = lambda **k: [{"name": n, "displayValue": str(v)} for n, v in k.items()]
def jug(n, tit=False, **k):
    return {"athlete": {"displayName": n}, "starter": tit, "stats": [{"name": a, "value": v} for a, v in {"totalShots": 0, "appearances": int(tit), **k}.items()]}
def espn(partes=(("1", "2"), ("0", "2")), estado="STATUS_FULL_TIME"):
    return {"header": {"competitions": [{"status": {"type": {"name": estado, "completed": estado == "STATUS_FULL_TIME"}},
                "competitors": [{"homeAway": l, "linescores": [{"displayValue": x} for x in p]} for l, p in zip(("home", "away"), partes)]}]},
            "boxscore": {"teams": [{"homeAway": "home", "statistics": est(wonCorners=10, totalShots=23, shotsOnTarget=8, foulsCommitted=10, yellowCards=1, redCards=0)},
                                   {"homeAway": "away", "statistics": est(wonCorners=5, totalShots=7, shotsOnTarget=3, foulsCommitted=8, yellowCards=1, redCards=1)}]},
            "rosters": [{"roster": [jug("Ricardo Horta", True, totalShots=2, shotsOnTarget=2, totalGoals=1, yellowCards=0), jug("Suplente Sentado"),
                                    *(jug(f"Titular {i}", True) for i in range(10))]}]}
R.X.espn = lambda ruta: espn()
r = R.partido_espn("1")
for k, v in {("goles", "", "mas", 4.5): True, ("goles@p1", "", "mas", 1.5): False, ("1x2", "", "1", None): True, ("corners", "", "menos", 15.0): "nula", ("tarjetas", "V", "mas", 1.5): True,
             ("tiros", "L", "menos", 14.5): False, ("1x2-corners", "", "1", None): True, ("spreads-corners", "", "2", 4.5): False, ("j:shots", "Horta, Ricardo", "mas", 1.5): True,
             ("j:goals", "Horta, Ricardo", "mas", 1.5): False, ("j:shots", "Sentado, Suplente", "mas", 0.5): "nula", ("j:shots", "Nadie, Don", "mas", 0.5): None,
             ("j:tackles", "Horta, Ricardo", "mas", 0.5): None, ("firstgoal", "", "1", None): None}.items():
    assert R.sale(k, r) == v and type(R.sale(k, r)) is type(v), (k, R.sale(k, r))
R.X.espn = lambda ruta: espn((("1", "0", "1", "0"), ("0", "1", "0", "0")))   # prórroga: solo valen los goles de los 90 minutos
r = R.partido_espn("1"); assert r["goles"] == (1, 1) and R.sale(("corners", "", "mas", 1.5), r) is None
R.X.espn = lambda ruta: espn(estado="STATUS_POSTPONED"); assert R.sale(("goles", "", "mas", 1.5), R.partido_espn("1")) == "nula"

# de principio a fin: se guarda una vez, se resuelve, y lo que no tiene datos no cuenta
hora = dt.datetime(2026, 12, 23, 20, tzinfo=F.MADRID)
ps = [{"local": "Braga", "visit": "Viseu", "liga": "Liga", "div": None, "hora": hora, "espn": ("soccer/por.1", "1", 0, 0, 0)},
      {"local": "Raro", "visit": "Otro", "liga": "Mali", "div": None, "hora": hora}]
ap = lambda g, c, *xs: {"nombre": g, "cuota": c, "prob": 0.5, "valor": 0, "patas": [{"partido": i, "k": k, "cuota": o, "prob": 0.7} for i, k, o in xs]}
bs = [ap("A", 1.5, (0, ["goles", "", "mas", 4.5], 1.5)), ap("A", 1.4, (0, ["goles", "", "mas", 5.5], 1.4)), ap("B", 3, (0, ["goles", "", "mas", 4.5], 1.5), (0, ["corners", "", "mas", 15.0], 2)),
      ap("B", 2, (0, ["goles", "", "mas", 5.5], 1.4), (1, ["goles", "", "mas", 2.5], 1.5))]
reg, antes = {}, hora - dt.timedelta(hours=3)
R.anota(reg, bs, ps, antes); R.anota(reg, bs, ps, antes + dt.timedelta(hours=1)); m = reg["2026-12"]
assert len(m["ap"]) == 4 and len(m["sel"]) == 4, m
R.X.espn = lambda ruta: {"events": []} if "scoreboard" in ruta else espn()
R.resuelve(reg, {}, hora + dt.timedelta(hours=3), []); assert [b["e"] for b in m["ap"]] == ["acertada", "fallada", "acertada", "pendiente"], m["ap"]
assert m["ap"][2]["c"] == 1.5   # la selección anulada cuenta a cuota 1
R.resuelve(reg, {}, hora + dt.timedelta(days=7), []); assert m["ap"][3]["e"] == "sin datos"
e = R.estadisticas(reg, lambda k: k[0], "B")
b = [1, 0, 0, 0, 1, 0.7, 0.5]
assert e["grupos"] == [["B", *b], ["A", 1, 1, 0, 0, 0, 0.5, -0.5]] and e["apuestas"] == b and [x[1:] for x in e["dias"]] == [b], e
print("bien")
