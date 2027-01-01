"""Prueba de la regla del árbitro: sin sus números no se recomiendan tarjetas ni faltas, y con ellos cambian las probabilidades."""
import sys, os, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import diario as D, contexto as X, modelo as M, fuentes as F

ahora = dt.datetime(2027, 1, 2, 10, tzinfo=F.MADRID)
ks = [("tarjetas@p1", "", "mas", 1.5), ("j:cards", "Uno", "si", None), ("1x2-bookings", "", "1", None), ("faltas@p1", "L", "menos", 5.5), ("corners", "", "mas", 9.5)]
def partidos(arb):
    ps = []
    for i in range(3):
        p = {"hora": ahora + dt.timedelta(hours=5), "local": f"A{i}", "visit": f"B{i}", "cuotas": {k: {"bet365": 2.1} for k in ks},
             "ref": {k: {"pinnacle": 0.48} for k in ks if k[0] != "j:cards"}, **({"arb": arb} if arb else {})}
        p["prob"] = D.probabilidades(p, {}); ps.append(p)
    return ps
def mercados(arb):
    ps = partidos(arb)
    return {x["k"][0] for b in D.boletos(ps, ahora.date(), ahora) for x in b["patas"]}, {k: v[0] for k, v in ps[0]["prob"].items()}
sin, p0 = mercados(None); severo, p1 = mercados((30, 5, .2, 26, 1.2, 1.15)); blando, p2 = mercados((30, 3, .1, 20, .8, .9))
assert sin == {"corners"}, sin
assert "1x2-bookings" in severo and "tarjetas@p1" in severo, severo
t, c, b, f, n = ks
assert p2[t] < p0[t] < p1[t] and p2[c] < p0[c] < p1[c] and p2[f] > p0[f] > p1[f] and p1[n] == p0[n] and p1[b] == p0[b], (p0, p1, p2)
assert p1[c] * 2.1 <= 1   # con una sola cuota nunca sale con valor
q = ["P Tierney", "D England", "F Hallam", "S Barrott"]
for t, a in (("Leeds United get Farai Hallam referee boost for Everton clash", "F Hallam"), ("Darren England to referee Ipswich vs Chelsea, Paul Tierney on VAR", "D England"),
             ("England referee blasted after Leeds v Everton", None), ("Barrott for Man Utd vs Newcastle, Paul Tierney for Man City", None)):
    assert X.arbitro_en(t, q) == a, (t, X.arbitro_en(t, q))
print("bien")
