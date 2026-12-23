"""Validación hacia delante: cada partido se predice solo con partidos anteriores.
Uso: python3 -I validar.py (después de diario.py) -> web/validacion.json"""
import sys, os, json, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
import modelo as M, fuentes as F

def corre(rutas):
    todos = sorted((p for r in rutas for p in M.leer_csv(r)), key=lambda p: p["fecha"])
    ultimo = M.leer_csv(rutas[-1]); ini = ultimo[0]["fecha"]
    vistos, mod, dia, out, res = defaultdict(int), None, None, [], []
    for p in ultimo:
        if p["fecha"] != dia:
            dia = p["fecha"]; mod = M.Modelo(todos, dia)
        h, a = p["local"], p["visit"]
        if min(vistos[h], vistos[a]) >= 5:
            P, med = M.mercados(mod, h, a)
            res.append((med, p))
            out += [(k, v, M.acierto(k, p)) for k, v in P.items()]
        vistos[h] += 1; vistos[a] += 1
    return out, res


def liga(l):
    a, b = F.temporadas(dt.date.today())
    out, res = corre([os.path.join(F.CACHE, f"{l}-{t}.csv") for t in (a, b)])
    n = len(out) // len(res) if res else 1
    cal, casa = defaultdict(lambda: [0, 0.0, 0]), []
    for i, (_, p) in enumerate(res):
        d = {k: (v, y) for k, v, y in out[i * n:(i + 1) * n]}
        for v, y in d.values():
            c = cal[int(v * 10)]; c[0] += 1; c[1] += v; c[2] += y
        for cols, ks in ((("H", "D", "A"), [("1x2", "", s, None) for s in "1X2"]),
                         ((">2.5", "<2.5"), [("goles", "", s, 2.5) for s in ("mas", "menos")])):
            for c, k in zip(cols, ks):
                o = F.num(p["raw"].get("B365" + c))
                if o:
                    casa.append((d[k][0], o, d[k][1]))
    return len(res), dict(cal), casa


if __name__ == "__main__":
    # temporada en curso, todas las ligas, con lo que ya descargó diario.py
    with ProcessPoolExecutor(4) as ex:
        R = list(ex.map(liga, F.LIGAS))
    cal, casa = defaultdict(lambda: [0, 0.0, 0]), []
    for _, c, h in R:
        casa += h
        for k, v in c.items():
            cal[k] = [x + y for x, y in zip(cal[k], v)]
    roi = lambda v: round(sum(o * y - 1 for _, o, y in v) / len(v), 4)
    val = [x for x in casa if x[0] * x[1] > 1]
    d = {"fecha": dt.date.today().isoformat(), "partidos": sum(r[0] for r in R),
         "calibracion": [[k, c[0], round(c[1] / c[0], 4), round(c[2] / c[0], 4)] for k, c in sorted(cal.items())],
         "roi_todas": roi(casa), "n_todas": len(casa), "roi_modelo": roi(val), "n_modelo": len(val)}
    with open(os.path.join(F.AQUI, "web", "validacion.json"), "w") as f:
        json.dump(d, f)
    print(json.dumps(d))
