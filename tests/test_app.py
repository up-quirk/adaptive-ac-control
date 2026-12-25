import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"adaptive_ac_control"))
import app
from model import analyze, default_config, validate, Series, fit


def row(t,state,*attrs):
    return [t,state,*attrs]+[None]*(4-len(attrs))


def setup():
    cfg=default_config()
    z=cfg["zones"][0]
    z.update(room="sensor.room",target="input_number.goal",outdoor="sensor.air")
    z["devices"][0]["climate"]="climate.a"
    z["devices"][1]["climate"]="climate.b"
    data={"sensor.room":[row(t,20+t/3600) for t in range(0,3601,120)],
          "input_number.goal":[row(0,22)],"sensor.air":[row(0,-2)],
          "climate.a":[row(0,"heat",24,25,"heating","Auto")],
          "climate.b":[row(0,"heat",23,24,"idle","Auto")]}
    return validate(cfg),data


class MemorySocket:
    def __init__(self,body):
        self.body=io.BytesIO(body)
        self.output=io.BytesIO()
    def makefile(self,*args,**kwargs):
        return self.body
    def sendall(self,b):
        self.output.write(b)


def client(path,body=None,peer="127.0.0.1",header=True):
    payload=app.encode(body) if body is not None else b""
    method="POST" if body is not None else "GET"
    intro=f"{method} {path} HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\nContent-Length: {len(payload)}\r\n"
    sock=MemorySocket((intro+("X-AC-UI: 1\r\n" if header else "")+"\r\n").encode()+payload)
    app.Handler(sock,(peer,3000),None)
    head,b=sock.output.getvalue().split(b"\r\n\r\n",1)
    return int(head.split()[1]),b


class Checks(unittest.TestCase):
    def setUp(self):
        self.cfg,self.data=setup()
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for key,val in (("ROOT",Path(tmp.name)),("LIVE",False)):
            p=patch.object(app,key,val)
            p.start()
            self.addCleanup(p.stop)

    def report(self,j=0):
        return analyze(self.data,self.cfg,0,j,0,3601)

    def test_change_only(self):
        self.assertEqual(len(Series([row(0,20),row(10,20),row(20,21)]).rows),2)

    def test_rate(self):
        r=self.report()
        self.assertEqual(r["fit"]["stats"]["cold"]["n"],6)
        self.assertAlmostEqual(r["fit"]["stats"]["rate"]["median"],1,places=2)
        self.assertEqual(r["actual"],0)

    def test_gap(self):
        self.data["sensor.room"]=[row(0,20),row(1080,20.6)]
        self.assertEqual(self.report()["fit"]["stats"]["rate"]["n"],0)
        self.assertEqual(self.report()["staleGaps"],1)

    def test_slow(self):
        self.cfg["zones"][0].update(cadence=0,stale=75)
        self.data["sensor.room"]=[row(900*i,20+i*.1) for i in range(5)]
        r=self.report()
        self.assertEqual((r["n"],r["cadence"],r["fit"]["window"]),(5,900,30))
        self.assertEqual(r["fit"]["stats"]["rate"]["n"],2)

    def test_shared_sensor(self):
        self.assertEqual(self.report(1)["fit"]["stats"]["warm"]["n"],0)
        self.cfg["zones"][0]["devices"][1]["room"]="sensor.second"
        self.data["sensor.second"]=self.data["sensor.room"]
        self.assertGreater(self.report(1)["fit"]["stats"]["warm"]["n"],0)

    def test_modes(self):
        for v in ("unavailable","off","cool","unknown","fan_only"):
            self.data["climate.a"]=[row(0,v,22,23)]
            self.assertEqual(self.report()["n"],0)

    def test_interruption(self):
        self.data["sensor.room"]=[row(0,20),row(600,20.25)]
        self.data["climate.a"] += [row(100,"off"),row(400,"heat",24,24)]
        self.assertEqual(self.report()["fit"]["stats"]["rate"]["n"],0)

    def test_enable_and_boost(self):
        self.cfg["zones"][0].update(enable="input_boolean.enable",boost="input_boolean.plus")
        self.assertEqual(self.report()["n"],0)
        self.data["input_boolean.enable"]=[row(0,"on")]
        self.data["input_boolean.plus"]=[row(0,"on")]
        self.assertEqual(self.report()["points"][0]["target"],22.5)
        self.assertEqual(self.report(1)["points"][0]["target"],22)

    def test_group_estimate(self):
        self.assertIsNone(self.report()["compressor"])
        for d in self.cfg["zones"][0]["devices"]:
            d.update(unit="Unit A",source="action")
        self.assertEqual(self.report(1)["compressor"]["active"],60)
        self.assertEqual(self.report(1)["compressor"]["starts"],0)

    def test_power_age(self):
        self.cfg["zones"][0]["devices"][0].update(source="kw",power="sensor.power",powerAge=2)
        self.data["sensor.power"]=[row(0,0),row(60,.2),row(600,.25)]
        estimate=self.report()["compressor"]
        self.assertEqual((estimate["active"],estimate["known"],estimate["starts"]),(6,7,1))

    def test_validate(self):
        for k,v in [("room","../file"),("band",-1),("cadence",99999),("limit",20.5)]:
            cfg=default_config()
            cfg["zones"][0][k]=v
            with self.assertRaises(ValueError):
                validate(cfg)

    def test_learning_pause(self):
        self.cfg["zones"][0]["learn"]=False
        self.assertEqual(app.fit_all(self.cfg,self.data,0,3601,{}),{})
        self.cfg["zones"][0]["learn"]=True
        self.assertEqual(set(app.fit_all(self.cfg,self.data,0,3601,{})),{"0.0","0.1"})

    def test_routes(self):
        for path in ("/","/ui.js","/style.css","/api/status"):
            self.assertEqual(client(path)[0],200)
        for path in ("/../app.py","/api/services/climate/turn_on","/api/states/sensor.example"):
            self.assertEqual(client(path)[0],404)
        self.assertEqual(client("/api/config",self.cfg,header=False)[0],400)
        self.assertEqual(client("/api/config",self.cfg)[0],200)
        self.assertEqual(json.loads(client("/api/status")[1])["config"],self.cfg)
        self.assertEqual(client("/api/report",dict(zone=0,device=1,start=0,end=600))[0],400)
        self.assertEqual(client("/",peer="192.0.2.1")[0],403)

    def test_demo(self):
        end=app.now()
        for i,j in [(0,0),(0,1),(1,0)]:
            code,data=client("/api/report",dict(zone=i,device=j,start=end-86400,end=end))
            self.assertEqual(code,200)
            result=json.loads(data)
            self.assertTrue(result["demo"])
            self.assertGreater(result["n"],40)

    def test_read_only_and_cache(self):
        current=app.now()
        with patch.object(app,"LIVE",True),patch.dict(app.os.environ,{"SUPERVISOR_TOKEN":"test"}),\
             patch.object(app.http.client,"HTTPConnection") as ctor:
            self.assertEqual(client("/")[0],403)
            self.assertEqual(client("/",peer="172.30.32.2")[0],200)
            response=ctor.return_value.getresponse.return_value
            response.status=200
            response.read.return_value=app.encode([[dict(entity_id="sensor.room",state="21.4",
                last_updated=app.stamp(current-5),last_changed=app.stamp(current-100))]])
            app.ingest(self.cfg,current-300,current)
            app.ingest(self.cfg,current-300,current)
            rows=app.cached(self.cfg,current-300,current)
            self.assertEqual(len(rows["sensor.room"]),1)
            self.assertEqual(rows["sensor.room"][0][0],current-5)
            for call in ctor.return_value.request.call_args_list:
                self.assertEqual(call.args[0],"GET")
                self.assertTrue(call.args[1].startswith("/core/api/history/period/"))
                self.assertIn("significant_changes_only=0",call.args[1])
            with self.assertRaises(ValueError):
                app.get_core("services/climate/turn_on")
            response.status=302
            with self.assertRaises(RuntimeError):
                app.get_core("states")


if __name__=="__main__":
    unittest.main()
