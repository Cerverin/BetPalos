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
# anuncios oficiales ingleses
web = {"fixtures?": {"content": [{"altIds": {"opta": "g11"}, "teams": [{"team": {"name": "Manchester United"}}, {"team": {"name": "Leeds United"}}]}]},
       "search/": {"hits": {"hit": [{"response": {"id": 7, "date": "2026-12-28T10:00", "title": "Premier League referee appointments: Matchweek 20 officials",
                   "body": '<div data-match-reference="11"></div><p><strong>Referee:</strong> Paul Tierney. <strong>VAR:</strong> Tim Wood.</p><div data-match-reference="12"></div><p><strong>Referee:</strong> Rob Jones.</p>'}}]}}}
efl = {"category/": '<a href="/news/2026/december/28/referee-appointments--29-december/">', "/28/": r"<h5>Plymouth Argyle v Luton Town (15:00)</h5>\n<p><br />Referee: Leigh Doughty<br />Assistant Referees: A B</p>\n<h5>Derby County v Stoke City</h5>\n<p>Referee: Jamie O'Connor<br />"}
X.trae = lambda u, *a, **k: next((X.json.dumps(v).encode() for c, v in web.items() if c in u), None) or next(v.encode() for c, v in efl.items() if c in u)
av = []; l = X.designaciones(ahora.date(), av)
ps = [{"div": d, "local": a, "visit": b} for d, a, b in (("E0", "Man United", "Leeds"), ("E2", "Plymouth", "Luton"), ("E1", "Derby", "Stoke"), ("E1", "Stoke", "Derby"))]
X.pon_designaciones(ps, l)
assert not av and len(l) == 3 and [p.get("desig", [None])[0] for p in ps] == ["Paul Tierney", "Leigh Doughty", "Jamie O'Connor", None], (av, l, ps)
print("bien")
