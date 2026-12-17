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

def norm(s):
    import unicodedata
    s = unicodedata.normalize("NFKD", re.sub(r"[™®]", "", str(s or ""))).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\bps[45]\b", " ", s)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split()).removesuffix(" e").strip()

def buscar(termo):
    q = urllib.parse.urlencode({"operationName": "getSearchResults",
        "variables": json.dumps({"countryCode": "BR", "languageCode": "pt", "nextCursor": "", "pageOffset": 0, "pageSize": 24, "searchTerm": termo}),
        "extensions": json.dumps({"persistedQuery": {"version": 1, "sha256Hash": "4df6284f982e57bec70f23c77e2c219dc792eb19af7fb3d3a81767aa3f1958aa"}})})
    h = {**UA, "content-type": "application/json", "x-psn-store-locale-override": "pt-BR", "Origin": "https://store.playstation.com"}
    with urllib.request.urlopen(urllib.request.Request("https://web.np.playstation.com/api/graphql/v1/op?" + q, headers=h), timeout=30) as r:
        res = json.load(r)["data"]["universalSearch"]["results"]
    return [x for x in res if x.get("__typename") == "Product" and x.get("price")]

def achar_link(nome):
    res = buscar(nome)
    full = [x for x in res if x.get("localizedStoreDisplayClassification") == "Jogo completo"] or res
    if not full: return None
    exato = [x for x in full if norm(x.get("name")) == norm(nome)]
    return "https://store.playstation.com/pt-br/product/" + (exato or full)[0]["id"]

def plano_plus(url, nome):
    """Extra/Deluxe/Essential se incluso, "" se não, None se não deu pra saber."""
    pid = url.rstrip("/").split("/")[-1]
    res = buscar(norm(nome))
    x = next((x for x in res if x["id"] == pid), None)
    if not x: return None
    p = x["price"]; t = p.get("upsellText") or ""
    if "PS_PLUS" in (p.get("upsellServiceBranding") or []) + (p.get("serviceBranding") or []):
        for plano in ("Essential", "Extra", "Deluxe"):
            if plano.lower() in t.lower(): return plano
    return ""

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
        if not g.get("url") and g.get("nome"):
            try:
                achado = achar_link(g["nome"])
            except Exception as e:
                print("  erro na busca:", type(e).__name__, e); continue
            if not achado: print("  não achei:", g["nome"]); continue
            g["url"] = achado; del g["nome"]
            with open("games.json", "w", encoding="utf-8") as f: json.dump(games, f, ensure_ascii=False, indent=2)
        url = g.get("url", ""); print("→", url)
        if not url.startswith("https://store.playstation.com/"): print("  link ignorado"); continue
        try:
            html = fetch(url); r = parse(html) if html else None
            if not r or r["price"] is None: print("  preço não encontrado"); continue
            h = hist.setdefault(url, {"points": []}); pts = h["points"]
            m = motivo(r["price"], g.get("alvo"), pts)
            if m: avisos.append(f"{m}\n*{r['name']}*\n{brl(pts[-1][1])} → *{brl(r['price'])}*\n{url}")
            h.update(name=r["name"], image=r["image"], base=r["base"], checked=HOJE)
            try:
                pl = plano_plus(url, r["name"])
                if pl is not None: h["plus"] = pl
                print("  plus:", repr(pl))
            except Exception as e: print("  plus indisponível:", type(e).__name__, e)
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
