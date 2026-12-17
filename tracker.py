"""Robô do PS Radar: lê games.json, consulta a PS Store BR, grava histórico e avisa no WhatsApp."""
import json, os, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130 Safari/537.36",
      "Accept-Language": "pt-BR,pt;q=0.9"}
HIST = "data/history.json"
HOJE = datetime.now(timezone(timedelta(hours=-3))).date().isoformat()

def num(v):
    if isinstance(v, (int, float)): return float(v)
    m = re.search(r"\d[\d.,]*", str(v or ""))
    if not m: return None
    s = m.group()
    if "," in s: s = s.replace(".", "").replace(",", ".")
    return float(s)

def parse(html):
    out = {"name": None, "image": None, "price": None, "base": None}
    for blob in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', html, re.S):
        try: d = json.loads(blob)
        except ValueError: continue
        for o in d if isinstance(d, list) else [d]:
            if not isinstance(o, dict) or not o.get("offers"): continue
            of = o["offers"][0] if isinstance(o["offers"], list) else o["offers"]
            if of.get("priceCurrency", "BRL") != "BRL": continue
            out.update(name=o.get("name"), image=o.get("image"), price=num(of.get("price")))
            break
    b = re.search(r'"basePrice"\s*:\s*"([^"]*\d[^"]*)"', html)
    d = re.search(r'"discountedPrice"\s*:\s*"([^"]*\d[^"]*)"', html)
    if b: out["base"] = num(b.group(1))
    if out["price"] is None and d: out["price"] = num(d.group(1))
    if not out["name"]:
        t = re.search(r'property="og:title"\s+content="([^"]+)"', html)
        if t: out["name"] = t.group(1)
    if not out["image"]:
        t = re.search(r'property="og:image"\s+content="([^"]+)"', html)
        if t: out["image"] = t.group(1)
    if out["price"] is not None and (not out["base"] or out["base"] < out["price"]):
        out["base"] = out["price"]
    return out

def fetch(url):
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:
            print(f"  tentativa {i+1}: {type(e).__name__}: {e}"); time.sleep(4 * (i + 1))

def brl(v): return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

def whatsapp(msg):
    phone, key = os.getenv("WA_PHONE"), os.getenv("WA_APIKEY")
    if not (phone and key): print("WhatsApp não configurado:\n" + msg); return
    q = urllib.parse.urlencode({"phone": phone, "text": msg, "apikey": key})
    try:
        urllib.request.urlopen("https://api.callmebot.com/whatsapp.php?" + q, timeout=30)
        print("WhatsApp enviado")
    except Exception as e: print("Falha no WhatsApp:", type(e).__name__)

def motivo(p, alvo, pontos):
    if not pontos: return None
    ant = pontos[-1][1]
    if p >= ant: return None
    if alvo and p <= alvo: return "🎯 bateu seu preço-alvo"
    if p < min(x[1] for x in pontos): return "🏆 menor preço já visto"
    return "📉 o preço caiu"

def main():
    if os.getenv("TESTE_WHATSAPP") == "true":
        whatsapp("🎮 PS Radar conectado! Os alertas vão chegar por aqui.")
    games = json.load(open("games.json", encoding="utf-8"))
    hist = json.load(open(HIST, encoding="utf-8")) if os.path.exists(HIST) else {}
    avisos, ok = [], 0
    for g in games:
        url = g["url"]; print("→", url)
        if not url.startswith("https://store.playstation.com/"): print("  link ignorado"); continue
        try:
            html = fetch(url); r = parse(html) if html else None
            if not r or r["price"] is None: print("  preço não encontrado"); continue
            h = hist.setdefault(url, {"points": []}); pts = h["points"]
            m = motivo(r["price"], g.get("alvo"), pts)
            if m: avisos.append(f"{m}\n*{r['name']}*\n{brl(pts[-1][1])} → *{brl(r['price'])}*\n{url}")
            h.update(name=r["name"], image=r["image"], base=r["base"], checked=HOJE)
            if pts and pts[-1][0] == HOJE: pts[-1][1] = r["price"]
            else: pts.append([HOJE, r["price"]])
            ok += 1; print(f"  {r['name']}: {brl(r['price'])}")
        except Exception as e: print("  erro:", type(e).__name__, e)
        time.sleep(2)
    os.makedirs("data", exist_ok=True)
    with open(HIST + ".tmp", "w", encoding="utf-8") as f: json.dump(hist, f, ensure_ascii=False, indent=1)
    os.replace(HIST + ".tmp", HIST)
    for a in avisos: whatsapp(a); time.sleep(5)
    if games and not ok: sys.exit("Nenhum preço lido - veja o log acima.")

if __name__ == "__main__": main()
