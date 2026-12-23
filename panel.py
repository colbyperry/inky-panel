#!/usr/bin/env python3
"""Weather + calendar e-ink panel that shows album art while music plays."""
import argparse, datetime as dt, hashlib, io, json, logging, math, os, threading, time
from urllib.parse import urljoin
from zoneinfo import ZoneInfo
from PIL import Image, ImageDraw, ImageFont, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
log = logging.getLogger("panel")
K, W, Y, RD, BL = (0, 0, 0), (255, 255, 255), (255, 255, 0), (255, 0, 0), (0, 0, 255)

def font(size, bold=False):
    return ImageFont.truetype(f"{HERE}/fonts/{'bold' if bold else 'regular'}.ttf", size)

# ---------- deciding what to show ----------
class Chooser:
    """Decides between 'idle' and an album, with debounce so skips and pauses don't flash the panel."""
    def __init__(self, settle=10, linger=300):
        self.settle, self.linger = settle, linger
        self.media, self.key, self.since, self.last_playing = {}, None, 0, None

    @staticmethod
    def album_key(m):
        if m.get("state") not in ("playing", "buffering") or not m.get("art"):
            return None
        return f"{m.get('album') or m.get('title') or ''}|{'' if m.get('album') else m.get('artist') or ''}"

    def update(self, m, now):
        key = self.album_key(m)
        if key != self.key:
            if self.key is not None and key is None:
                self.last_playing = now
            self.key, self.since = key, now
        if key is not None:
            self.media = m
        self.state = m.get("state")

    def choose(self, showing, now):
        """showing: 'idle' or an album key. Returns what should be on screen."""
        if self.key is not None:
            return self.key if now - self.since >= self.settle else showing
        if showing == "idle":
            return "idle"
        # Playing something without art (TV, line-in) goes back quickly; pause/stop lingers.
        wait = self.settle if getattr(self, "state", None) == "playing" else self.linger
        return "idle" if now - self.since >= wait else showing

# ---------- calendar ----------
def get_events(urls, tz, today):
    import icalendar, recurring_ical_events, requests
    out, ok = {}, True
    start = dt.datetime.combine(today, dt.time(), tz); end = start + dt.timedelta(days=3)  # one spare day so midnight works before the next fetch
    for i, url in enumerate(urls):
        try:
            r = requests.get(url.replace("webcal://", "https://"), timeout=40); r.raise_for_status()
            for ev in recurring_ical_events.of(icalendar.Calendar.from_ical(r.content)).between(start, end):
                if str(ev.get("STATUS", "")).upper() == "CANCELLED":
                    continue
                s = ev["DTSTART"].dt; e = ev["DTEND"].dt if "DTEND" in ev else s
                allday = not isinstance(s, dt.datetime)
                if not allday:
                    s = (s if s.tzinfo else s.replace(tzinfo=tz)).astimezone(tz)
                    e = (e if e.tzinfo else e.replace(tzinfo=tz)).astimezone(tz)
                t = " ".join(str(ev.get("SUMMARY", "Untitled")).split())
                out[(str(s), t)] = dict(allday=allday, start=s, end=e, title=t)
        except Exception as x:
            ok = False
            log.warning("calendar %d failed: %s", i + 1, type(x).__name__)  # never log the private URL
    evs = list(out.values())
    named = {(str(e["start"]), str(e["end"])) for e in evs if e["title"] != "Busy"}
    return [e for e in evs if e["title"] != "Busy" or (str(e["start"]), str(e["end"])) not in named], ok

def events_for(events, day, now):
    res = []
    for e in events:
        if e["allday"]:
            if e["start"] <= day < max(e["end"], e["start"] + dt.timedelta(days=1)):
                res.append((0, "", "All day", e["title"]))
        else:
            on_day = e["start"].date() == day or (e["start"].date() < day and e["end"].date() >= day and e["end"].time() > dt.time())
            if on_day and max(e["end"], e["start"] + dt.timedelta(minutes=1)) > now:
                label = e["start"].strftime("%-I:%M") + ("a" if e["start"].hour < 12 else "p")
                res.append((1, e["start"].isoformat(), label if e["start"].date() == day else "Cont.", e["title"]))
    return [(t, n) for _, _, t, n in sorted(res)]

def split_rows(today, tomorrow):
    """Today takes all the rows it needs; tomorrow gets the rest. Returns (today rows, tomorrow rows or None to hide it)."""
    n = max(today, 1)
    if n <= 7: return n, min(tomorrow, 7 - n)
    return (8, 0) if n == 8 else (9, None)

# ---------- drawing ----------
def fit(d, t, f, w):
    if d.textlength(t, font=f) <= w:
        return t
    while t and d.textlength(t + "…", font=f) > w:
        t = t[:-1]
    return t.rstrip() + "…"

def sun(d, x, y, r):
    for a in range(0, 360, 45):
        c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
        d.line([x + c*r*1.3, y + s*r*1.3, x + c*r*1.7, y + s*r*1.7], fill=K, width=max(2, int(r/7)))
    d.ellipse([x-r, y-r, x+r, y+r], fill=Y, outline=K, width=3)

def moon(d, x, y, r):
    d.ellipse([x-r, y-r, x+r, y+r], fill=Y, outline=K, width=3)
    d.ellipse([x-r*.3, y-r*1.15, x+r*1.4, y+r*.55], fill=W, outline=K, width=3)
    d.rectangle([x+r*.72, y-r*1.2, x+r*1.5, y+r*.6], fill=W)

def cloud(d, x, y, s):
    for g, c in ((3, K), (0, W)):
        for dx, dy, r in ((-.8, .15, .5), (0, -.2, .75), (.8, .1, .55)):
            d.ellipse([x+(dx-r)*s-g, y+(dy-r)*s-g, x+(dx+r)*s+g, y+(dy+r)*s+g], fill=c)
        d.rectangle([x-.8*s, y+.1*s-g, x+.8*s, y+.65*s+g], fill=c)

def icon(d, cond, x, y, s):
    if cond in ("sunny", "clear"): return sun(d, x, y, s*.6)
    if cond == "clear-night": return moon(d, x, y, s*.7)
    if cond == "partlycloudy":
        sun(d, x+s*.45, y-s*.4, s*.42); return cloud(d, x-s*.1, y+s*.15, s*.75)
    if cond in ("cloudy", "exceptional"): return cloud(d, x, y, s*.9)
    if cond in ("windy", "windy-variant", "fog"):
        for i, w in enumerate((.9, .6, .9)):
            d.line([x-s*w, y+(i-1)*s*.4, x+s*w, y+(i-1)*s*.4], fill=K, width=5)
        return
    cloud(d, x, y-s*.25, s*.8)
    marks = (-.6, 0, .6)
    if "lightning" in cond:
        d.polygon([(x+a*s, y+b*s) for a, b in ((.1, .25), (-.3, .75), (-.02, .75), (-.15, 1.15), (.35, .6), (.05, .6))], fill=Y, outline=K)
        marks = (-.65, .65) if "rainy" in cond else ()
    for n, i in enumerate(marks):
        mx, my = x+i*s, y+s*.75
        if cond == "snowy" or (cond == "snowy-rainy" and n % 2 == 0):
            for a in (0, 60, 120):
                c, t = math.cos(math.radians(a))*s*.17, math.sin(math.radians(a))*s*.17
                d.line([mx-c, my-t, mx+c, my+t], fill=BL, width=3)
        elif cond == "hail":
            d.ellipse([mx-5, my-5, mx+5, my+5], fill=BL)
        else:
            d.line([mx+s*.08, my-s*.2, mx-s*.08, my+s*.2], fill=BL, width=4)

def precip(day):
    p = day.get("precip")
    return "Dry" if p is not None and p < .01 else f"Precip {p:.2f} in" if p is not None else ""

def temp(v):
    return "–" if v is None else f"{round(v)}°"

def draw_idle(weather, events, now):
    im = Image.new("RGB", (480, 800), W); d = ImageDraw.Draw(im); today = now.date()
    d.text((24, 18), now.strftime("%A"), font=font(46, True), fill=K)
    d.text((24, 74), now.strftime("%B %-d"), font=font(28), fill=K)
    d.line([24, 122, 456, 122], fill=K, width=3); d.line([240, 140, 240, 384], fill=K, width=2)
    days = (weather or {}).get("days", [])
    for i, name in enumerate(("Today", "Tomorrow")):
        x = 24 + i*232; d.text((x, 134), name, font=font(26, True), fill=K)
        if i >= len(days):
            d.text((x, 220), "No forecast", font=font(22), fill=K); continue
        w = days[i]; icon(d, w["condition"], x+96, 232, 56)
        hi = temp(w.get("high")); d.text((x, 296), hi, font=font(50, True), fill=RD)
        d.text((x + d.textlength(hi, font=font(50, True)) + 16, 312), temp(w.get("low")), font=font(34), fill=BL)
        d.text((x, 360), precip(w), font=font(20), fill=K)
    lists = [events_for(events or [], today + dt.timedelta(days=i), now) for i in (0, 1)]
    n0, n1 = split_rows(len(lists[0]), len(lists[1]))
    y = 400
    for name, evs, n in (("Today", lists[0], n0), ("Tomorrow", lists[1], n1)):
        if n is None: continue
        full = name == "Tomorrow" and n0 >= 7  # no rows left, header only
        d.rectangle([0, y, 480, y+36], fill=K); d.text((24, y+3), name, font=font(24, True), fill=W)
        if len(evs) > n or full:
            t = f"+{len(evs)-n} more" if n else f"{len(evs)} event{'s' * (len(evs) != 1)}" if evs else "Nothing scheduled"
            d.text((456 - d.textlength(t, font=font(20)), y+6), t, font=font(20), fill=W)
        y += 44
        if not evs and not full:
            d.text((24, y), "Calendar unavailable" if events is None else "Nothing scheduled" if name == "Tomorrow" else "Nothing else today", font=font(22), fill=K); y += 38
        for t, title in evs[:n]:
            d.text((24, y), t, font=font(22, True), fill=K)
            d.text((122, y), fit(d, title, font(22), 334), font=font(22), fill=K); y += 38
        y += 10
    return im

def draw_media(media, art, weather):
    im = Image.new("RGB", (480, 800), W); d = ImageDraw.Draw(im)
    im.paste(ImageOps.fit(art.convert("RGB"), (480, 480), Image.Resampling.LANCZOS), (0, 0))
    title = media.get("album") or media.get("title") or ""
    d.text((24, 494), fit(d, title, font(38, True), 432), font=font(38, True), fill=K)
    d.text((24, 548), fit(d, media.get("artist") or "", font(28), 432), font=font(28), fill=K)
    d.line([24, 604, 456, 604], fill=K, width=2); d.line([240, 620, 240, 784], fill=K, width=2)
    for i, w in enumerate((weather or {}).get("days", [])[:2]):
        x = 24 + i*232; d.text((x, 616), ("Today", "Tomorrow")[i], font=font(24, True), fill=K)
        icon(d, w["condition"], x+46, 704, 38)
        d.text((x+112, 652), temp(w.get("high")), font=font(42, True), fill=RD)
        d.text((x+112, 704), temp(w.get("low")), font=font(30), fill=BL)
        d.text((x, 758), precip(w), font=font(20), fill=K)
    return im

def get_art(base, path):
    import requests
    r = requests.get(urljoin(base, path), timeout=20); r.raise_for_status()
    return Image.open(io.BytesIO(r.content))

# ---------- service ----------
class Service:
    def __init__(self, cfg):
        self.cfg, self.tz = cfg, ZoneInfo(cfg["timezone"])
        self.base = cfg["mqtt"].get("topic", "inkypi01")
        self.chooser = Chooser(cfg.get("settle_seconds", 10), cfg.get("linger_seconds", 300))
        self.lock, self.wake = threading.Lock(), threading.Event()
        self.weather, self.force, self.showing, self.hash = None, False, "idle", None
        self.events, self.fetched, self.next_idle, self.retry_at = None, False, 0, 0

    def calendar_loop(self):
        while True:
            try:
                ev, ok = get_events(self.cfg["calendars"], self.tz, dt.datetime.now(self.tz).date())
                with self.lock:
                    if ok or (self.events is None and ev): self.events = ev
            except Exception:
                log.exception("calendar refresh failed")
            with self.lock: self.fetched, self.next_idle = True, 0
            self.wake.set(); time.sleep(900)

    def start_mqtt(self):
        import paho.mqtt.client as mqtt
        m = self.cfg["mqtt"]; c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=self.base)
        c.username_pw_set(m["username"], m["password"]); c.will_set(f"{self.base}/status", "offline", retain=True)
        c.on_connect, c.on_message = self.on_connect, self.on_message
        c.connect_async(m["host"], m.get("port", 1883)); c.loop_start(); self.client = c

    def on_connect(self, c, u, flags, reason, props):
        log.info("mqtt: %s", reason)
        if reason.is_failure: return
        dev = {"identifiers": [self.base], "name": "InkyPi01 Panel", "manufacturer": "Pimoroni", "model": "Inky Impression 7.3 Spectra 6"}
        common = {"device": dev, "availability_topic": f"{self.base}/status"}
        for kind, oid, extra in (
            ("button", "refresh", {"name": "Refresh", "command_topic": f"{self.base}/refresh", "icon": "mdi:refresh"}),
            ("sensor", "last_updated", {"name": "Last updated", "state_topic": f"{self.base}/last_updated", "device_class": "timestamp"}),
            ("sensor", "view", {"name": "View", "state_topic": f"{self.base}/view", "icon": "mdi:image-frame"})):
            c.publish(f"homeassistant/{kind}/{self.base}/{oid}/config", json.dumps({**common, **extra, "unique_id": f"{self.base}_{oid}"}), retain=True)
        c.publish(f"{self.base}/status", "online", retain=True)
        c.subscribe([(f"{self.base}/{t}", 1) for t in ("weather", "media", "refresh")])

    def on_message(self, c, u, msg):
        try:
            with self.lock:
                if msg.topic.endswith("/refresh"):
                    if not msg.retain: self.force = True
                elif msg.topic.endswith("/weather"):
                    self.weather = json.loads(msg.payload); self.next_idle = 0
                else:
                    self.chooser.update(json.loads(msg.payload), time.monotonic())
            self.wake.set()
        except Exception:
            log.exception("bad message on %s", msg.topic)

    def show(self, im, view):
        h = hashlib.sha256(im.tobytes()).hexdigest()
        if h != self.hash or self.force:
            log.info("updating panel: %s", view)
            from inky.auto import auto
            p = auto(); p.set_image(im.rotate(90, expand=True), saturation=self.cfg.get("saturation", .5)); p.show()
            self.hash = h
            self.client.publish(f"{self.base}/last_updated", dt.datetime.now(self.tz).isoformat(timespec="seconds"), retain=True)
        self.client.publish(f"{self.base}/view", view, retain=True)

    def tick(self):
        t = time.monotonic()
        with self.lock:
            want, media, weather, force = self.chooser.choose(self.showing, t), dict(self.chooser.media), self.weather, self.force
        if want != "idle":
            if (want != self.showing or force) and t >= self.retry_at:
                try:
                    art = get_art(self.cfg["ha_url"], media["art"])
                except Exception as x:
                    log.warning("album art failed: %s", type(x).__name__); self.retry_at = t + 60; self.force = False; return
                self.show(draw_media(media, art, weather), "Album art"); self.showing, self.force = want, False
            return
        if want != self.showing or force or t >= self.next_idle:
            if not self.fetched: return  # first calendar download still running
            with self.lock: events, self.next_idle = self.events, t + 900
            now = dt.datetime.now(self.tz)
            self.show(draw_idle(weather, events, now), "Weather and calendar")
            self.showing, self.force = "idle", False

    def run(self):
        threading.Thread(target=self.calendar_loop, daemon=True).start(); self.start_mqtt(); time.sleep(5)  # let retained weather/media arrive before the first draw
        while True:
            try: self.tick()
            except Exception:
                log.exception("update failed; retrying in 60s"); time.sleep(60)
            self.wake.wait(5); self.wake.clear()

if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("--config", default=f"{HERE}/config.json")
    a.add_argument("--render", metavar="DIR", help="write PNGs from DIR/sample.json; never touches the panel or MQTT"); a = a.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s"); cfg = json.load(open(a.config))
    if a.render:
        s = json.load(open(f"{a.render}/sample.json")); tz = ZoneInfo(cfg["timezone"]); now = dt.datetime.now(tz); t = time.time()
        ev, ok = get_events(cfg["calendars"], tz, now.date()); log.info("calendars ok=%s events=%d %.1fs", ok, len(ev), time.time()-t); t = time.time()
        draw_idle(s["weather"], ev, now).save(f"{a.render}/idle.png"); log.info("idle drawn %.1fs", time.time()-t); t = time.time()
        draw_media(s["media"], get_art(cfg["ha_url"], s["media"]["art"]), s["weather"]).save(f"{a.render}/playing.png"); log.info("media drawn %.1fs", time.time()-t)
    else:
        Service(cfg).run()
