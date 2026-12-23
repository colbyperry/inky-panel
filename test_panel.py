import datetime as dt, unittest
import panel
from unittest import mock
from panel import Service, Chooser, events_for, draw_idle, icon
from PIL import Image, ImageDraw
P=lambda al,st="playing",art="/a",ti="t":dict(state=st,album=al,art=art,title=ti,artist="x")
class T(unittest.TestCase):
    def test_flow(self):
        c=Chooser(10,300); self.assertEqual(c.choose("idle",0),"idle")
        c.update(P("A"),0); self.assertEqual(c.choose("idle",9),"idle"); a=c.choose("idle",10); self.assertNotEqual(a,"idle")
        c.update(P("A",ti="t2"),20); self.assertEqual(c.choose(a,21),a)                 # same album, new track
        c.update(P("B"),30); self.assertEqual(c.choose(a,35),a); b=c.choose(a,40); self.assertNotIn(b,(a,"idle"))
        c.update(P("B","paused"),50); self.assertEqual(c.choose(b,349),b); self.assertEqual(c.choose(b,350),"idle")
    def test_resume_no_refresh(self):
        c=Chooser(10,300); c.update(P("A"),0); a=c.choose("idle",10); c.update(P("A","paused"),20); c.update(P("A"),100)
        for t in (100,105,120): self.assertEqual(c.choose(a,t),a)
    def test_tv(self):
        c=Chooser(10,300); c.update(P("A"),0); a=c.choose("idle",10); c.update(P(None,art=None),20); self.assertEqual(c.choose(a,31),"idle")
        c=Chooser(10,300); c.update(P(None,art=None),0); self.assertEqual(c.choose("idle",99),"idle")
    def test_skipping(self):
        c=Chooser(10,300)
        for i in range(10): c.update(P(str(i)),i*5); self.assertEqual(c.choose("idle",i*5+4),"idle")
    def test_events(self):
        z=dt.timezone.utc; D=dt.date(2026,12,23); n=dt.datetime(2026,12,23,12,tzinfo=z); h=lambda x,d=23:dt.datetime(2026,12,d,x,tzinfo=z)
        E=[dict(allday=True,start=D,end=D+dt.timedelta(1),title="AD"),dict(allday=False,start=h(9),end=h(10),title="past"),
           dict(allday=False,start=h(11),end=h(13),title="now"),dict(allday=False,start=h(22),end=h(2,24),title="late")]
        self.assertEqual(events_for(E,D,n),[("All day","AD"),("11:00a","now"),("10:00p","late")])
        self.assertEqual(events_for(E,D+dt.timedelta(1),n),[("Cont.","late")])
        for k in (0,1,20): draw_idle(None,E*k,n)
    def test_service(self):
        s=Service({"timezone":"America/Detroit","mqtt":{},"ha_url":"http://x","calendars":[]}); shown=[]; s.client=mock.Mock()
        s.show=lambda im,v: shown.append(v); clk=[1000.0]
        with mock.patch.object(panel.time,"monotonic",lambda:clk[0]), mock.patch.object(panel,"get_art",lambda *a:Image.new("RGB",(64,64))):
            s.tick(); self.assertEqual(shown,[])                       # waits for calendars
            s.fetched,s.events=True,[]; s.tick(); s.tick(); self.assertEqual(shown,["Weather and calendar"])
            s.chooser.update(P("A"),clk[0]); s.tick(); clk[0]+=10; s.tick(); s.tick(); self.assertEqual(shown[1:],["Album art"])
            s.force=True; s.tick(); self.assertEqual(shown[2:],["Album art"])
            s.chooser.update(P("A","paused"),clk[0]); s.tick(); clk[0]+=300; s.tick(); self.assertEqual(shown[3:],["Weather and calendar"])
            clk[0]+=901; s.tick(); self.assertEqual(len(shown),5)
    def test_rows(self):
        for a,b,w in ((0,9,(1,6)),(2,9,(2,5)),(5,5,(5,2)),(5,1,(5,1)),(7,5,(7,0)),(8,5,(8,0)),(9,5,(9,None)),(20,0,(9,None))): self.assertEqual(panel.split_rows(a,b),w)
    def test_icons(self):
        d=ImageDraw.Draw(Image.new("RGB",(200,200)))
        for c in "clear-night cloudy exceptional fog hail lightning lightning-rainy partlycloudy pouring rainy snowy snowy-rainy sunny windy windy-variant".split(): icon(d,c,100,100,50)
unittest.main()
