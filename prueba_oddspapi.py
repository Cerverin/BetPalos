"""Prueba del lector de OddsPapi con respuestas inventadas que siguen su documentación (no son cuotas reales)."""
import sys, os, json, datetime as dt, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fuentes as F, diario as D, modelo as M
F.CACHE = tempfile.mkdtemp(); F.time.sleep = lambda s: None
mk = lambda i, t, h, outs, pp=False, per="fulltime": {"marketId": i, "marketType": t, "period": per, "handicap": h, "playerProp": pp,
     "marketName": t, "outcomes": [{"outcomeId": i + j, "outcomeName": n} for j, n in enumerate(outs)]}
CAT = [mk(101, "1x2", 0, ["1", "X", "2"]), mk(200, "totals-corners", 9.5, ["Over", "Under"]), mk(300, "totals", 2.25, ["Over", "Under"]),
       mk(400, "teamtotals-shotsongoal-team2", 3.5, ["Over", "Under"]), mk(500, "playertotals-shots", 1.5, ["Over", "Under"], True),
       mk(600, "1x2", 0, ["1", "X", "2"], per="p1"), mk(700, "spreads-european", -1, ["1", "X", "2"]),
       mk(800, "teamtotals-corners-team1", 4.5, ["Over", "Under"], per="p2"), mk(900, "players-shots", 0, ["0", "1+", "2+"], True)]
def odds(m):
    return {str(i): {"marketActive": True, "outcomes": {str(i + j): {"players": {pid: {"active": True, "price": p, "playerName": n}}}
            for j, p in enumerate(ps)}} for i, (ps, pid, n) in m.items()}
def baja(url, **_):
    assert "apiKey=K" in url
    if "account" in url: r = {"subscriptions": [{"is_active": True, "request_limit": 250, "request_count": 0}]}
    elif "/fixtures" in url: r = [{"fixtureId": i, "tournamentId": t, "sportId": s, "tournamentName": n, "categoryName": c, "startTime": h, "participant1Id": 1, "participant2Id": 2,
        "participant1Name": "Real Betis Seville", "participant2Name": "Atletico Madrid"} for i, t, s, n, c, h in FIX]
    elif "/sports" in url: r = [{"sportId": 10, "sportName": "Soccer"}, {"sportId": 11, "sportName": "Basketball"}]
    elif "/tournaments" in url: r = [{"tournamentId": 8, "tournamentName": "LaLiga", "categoryName": "Spain"}] if "=10" in url else []
    elif "/markets" in url: r = CAT
    elif "/participants" in url: r = {"1": "Real Betis Seville", "2": "Atletico Madrid"}
    elif "/settlements" in url: r = {"markets": {"500": {"outcomes": {"500": {"players": {"77": {"result": "WIN"}}}}}}}
    else:
        slug = url.split("bookmaker=")[1].split("&")[0].replace("%2B", "+")
        f = {"bet365.es": 1.0, "winamax.es": 1.03, "pinnacle+30": 1.04}[slug]
        r = [{"fixtureId": "a", "tournamentId": 8, "participant1Id": 1, "participant2Id": 2,
              "startTime": "2026-12-23T20:00:00.000Z", "bookmakerOdds": {slug: {"bookmakerIsActive": True, "markets": odds({
                  101: ([2.5 * f, 3.3 * f, 2.8 * f], "0", None), 200: ([1.9 * f, 1.85 * f], "0", None), 300: ([1.9, 1.9], "0", None),
                  400: ([1.7 * f, 2.05 * f], "0", None), 500: ([1.8 * f, 1.9 * f], "77", "Isco"), 600: ([3, 2.1, 3], "0", None), 700: ([4.5, 3.6, 1.7], "0", None),
                  800: ([1.8, 1.9], "0", None)})}}}]
    return json.dumps(r).encode()
F.baja = baja
class Reloj(dt.datetime):
    @classmethod
    def now(cls, tz=None): return cls(2026, 12, 23, 12, tzinfo=F.MADRID)
F.dt = type("dt", (), {**vars(dt), "datetime": Reloj})
H, M2 = "2026-12-23T20:00:00.000Z", "2026-12-24T20:00:00.000Z"
FIX = [("a", 8, 10, "LaLiga", "Spain", H), ("b", 206, 10, "Championship", "Scotland", H), ("c", 999, 10, "Ligue 1", "Mali", H), ("d", 998, 10, "U19 League", "Italy", H),
       ("e", 7, 10, "UEFA Champions League", "International Clubs", M2), ("f", 138, 11, "Euroleague", "International", H)]
av = []; hoy = dt.date(2026, 12, 23)
EQ = {d: ["Betis", "Ath Madrid", "Ath Bilbao"] if d == "SP1" else [] for d in F.LIGAS}
api = F.OddsPapi("K", hoy, av); ps, casas = api.partidos(EQ, "todo")
assert [(set(map(int, g.split(","))), n) for g, n in api.coste.items()] == [(set(F.GRANDES), 3), ({206, 999}, 1)], api.coste   # solo fútbol, sin juveniles
assert api.hechas == 1 + 3 + 1 + 1, api.hechas   # calendario, grandes, menores y catálogo de mercados
api2 = F.OddsPapi("K", hoy, av); assert len(api2.partidos(EQ, [])[0]) == len(ps) and api2.hechas == 0   # recalcular no gasta
p = ps[0]
assert (p["local"], p["visit"], p["div"]) == ("Betis", "Ath Madrid", "SP1"), p
assert p["hora"].hour == 21 and casas >= {"bet365", "winamax"}
assert set(p["cuotas"]) == {("1x2", "", s, None) for s in "1X2"} | {(m, e, s, l) for m, e, l in (("corners", "", 9.5), ("puerta", "V", 3.5), ("j:shots", "Isco", 1.5)) for s in ("mas", "menos")} \
    | {("1x2@p1", "", s, None) for s in "1X2"} | {("handicap3", "", s, -1.0) for s in "1X2"} | {("corners@p2", "L", s, 4.5) for s in ("mas", "menos")}
assert p["cuotas"]["corners", "", "mas", 9.5] == {"bet365": 1.9, "winamax": 1.9 * 1.03}
assert abs(sum(p["ref"]["1x2", "", s, None]["pinnacle"] for s in "1X2") - 1) < 1e-9
p["prob"] = D.probabilidades(p, {})
assert abs(sum(p["prob"]["doble", "", s, None][0] for s in ("1X", "12", "X2")) - 2) < 1e-9
bs = D.boletos([p], hoy, dt.datetime(2026, 12, 23, 12, tzinfo=F.MADRID))
assert bs and all(2 <= b["cuota"] <= 4 and len(b["patas"]) == 1 and min(x["cuota"] for x in b["patas"]) >= 1.19 for b in bs)
h = [{"estado": "pendiente", "cuota": 2, "patas": [{"id": "a", "ids": p["ids"]["j:shots", "Isco", "mas", 1.5], "hora": "2020", "div": "SP1", "k": ["j:shots", "Isco", "mas", 1.5],
     "dia": "2020-01-01", "local": "Betis", "visit": "Ath Madrid", "cuota": 2}]}]
F.OddsPapi("K", hoy, av).resultados(h); D.liquida(h, {})
assert h[0]["estado"] == "acertada", h
E = ["Man United", "Man City", "Sheffield United", "Sheffield Weds", "Nott'm Forest", "Brighton", "West Ham", "Real Madrid", "Ath Madrid", "Sociedad"]
for a, b in {"Manchester United": "Man United", "Manchester City": "Man City", "Brighton & Hove Albion": "Brighton", "Nottingham Forest": "Nott'm Forest",
             "West Ham United": "West Ham", "Real Madrid": "Real Madrid", "Atlético Madrid": "Ath Madrid", "Real Sociedad": "Sociedad", "Real Oviedo": None}.items():
    assert F.empareja(a, E) == b, (a, F.empareja(a, E))
# resolver apuestas: 2-1, con 0-1 al descanso
r = {"goles": (2., 1.), "corners": (5., 4.), "puerta": (4., 3.), "raw": {"HTHG": "0", "HTAG": "1"}}
for k, v in {("1x2@p1", "", "2", None): True, ("goles@p2", "", "mas", 1.5): True, ("halftime-fulltime", "", "2/1", None): True, ("handicap3", "", "X", -1.0): True,
             ("handicap", "", "2", 1.5): True, ("drawnobet", "", "2", None): False, ("correctscore", "", "2:1", None): True, ("cleansheet", "L", "si", None): False,
             ("winbothh", "L", "no", None): True, ("wineitherh", "V", "si", None): True, ("toscoreinbh", "V", "no", None): True, ("oddeven", "", "ODD", None): True,
             ("highestscoringh", "", "2ND", None): True, ("wintonil", "L", "no", None): True, ("corners@p1", "", "mas", 4.5): None, ("j:shots", "Isco", "mas", 1.5): None,
             ("doble@p1", "", "1X", None): False, ("corners", "", "mas", 8.5): True}.items():
    assert M.acierto(k, r) is v, (k, M.acierto(k, r))
assert M.acierto(("drawnobet@p2", "", "1", None), {"goles": (1., 1.), "raw": {"HTHG": "0", "HTAG": "0"}}) == "nula"
for a, b in {"Greenock Morton FC": "Morton", "Olympiacos Piraeus": "Olympiakos", "POT Iraklis": "Iraklis", "Sporting Gijon": "Sp Gijon", "Ayr United FC": "Ayr",
             "Queens Park FC": "Queen's Park", "Al Nassr": None}.items():
    q = F.empareja(a, ["Morton", "Olympiakos", "Iraklis", "Sp Gijon", "Ayr", "Queen's Park", "Panathinaikos"]); assert q == b, (a, q)
print("bien", av)
