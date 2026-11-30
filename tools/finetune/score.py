"""So kết quả hệ thống với đáp án (tự xem video). usage: score.py <outdir>"""
import json, sys
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2] / "src"))
from checkin.rules import evaluate, DEFAULT_POLICY
out = sys.argv[1]
pol = {**DEFAULT_POLICY, "uniform_check_enabled": True}
# đáp án: video -> danh sách lượt; mỗi lượt: (xe, [(mũ, đồng phục) mỗi người]); mũ: on/off/na ; xe: dien/dap/xang/bo ; đp: pass/fail
GT = {
 "kam4": [("dien", [("on","pass"),("on","pass")]), ("dap", [("na","pass")]), ("xang", [("na","fail")]), ("dien", [("on","pass"),("on","pass")]), ("dien", [("on","pass"),("on","pass")])],
 "jn8":  [("dien", [("on","fail"),("on","fail")]), ("dien", [("on","pass"),("on","pass")]), ("bo", [("na","pass")])],
 "qwx":  [("dien", [("on","pass"),("on","pass")]), ("dap", [("na","pass")]), ("xang", [("na","fail")])],
 "jyb":  [("dien", [("on","pass"),("on","pass")]), ("dien", [("on","pass")]), ("dien", [("on","fail")])],
 "jzw":  [("dien", [("on","pass")]), ("dien", [("on","pass")]), ("dien", [("on","pass")]), ("dien", [("on","pass")])],
 "demo1": [("dien", [("on","pass"),("on","pass")]), ("dien", [("on","pass"),("on","pass")])],
}
VMAP = {"xe_dien": "dien", "xe_dap": "dap", "xe_may": "xang", "xe_may_thuong": "xang", "xe_may_50cc": "xang", None: "?"}
tot = {"visits": 0, "visits_ok": 0, "veh": 0, "veh_ok": 0, "helm": 0, "helm_ok": 0, "uni": 0, "uni_ok": 0, "people": 0, "people_found": 0}
for k, gt in GT.items():
    try:
        evs = [json.loads(l) for l in open(f"{out}/{k}/events.jsonl", encoding="utf-8")]
    except FileNotFoundError:
        print(k, "MISSING"); continue
    visits = {}
    for e in evs:
        visits.setdefault(e["observations"]["lane"]["visit"], []).append(e)
    sv = [sorted(visits[v], key=lambda e: e["observations"]["lane"]["rider"]) for v in sorted(visits)]
    print(f"== {k}: {len(sv)} lượt hệ thống / {len(gt)} lượt thật")
    tot["visits"] += len(gt); tot["visits_ok"] += int(len(sv) == len(gt))
    for i, (gveh, gpeople) in enumerate(gt):
        tot["people"] += len(gpeople)
        if i >= len(sv):
            print(f"  lượt {i+1}: THIẾU"); tot["veh"] += 1; tot["helm"] += sum(h != "na" for h, _ in gpeople); tot["uni"] += len(gpeople); continue
        riders = sv[i]
        tot["people_found"] += min(len(riders), len(gpeople))
        o = riders[0]["observations"]; v = o["vehicle"]; vt = v.get("vehicle_type") or {}
        sveh = "bo" if v.get("association") == "none" else VMAP.get(vt.get("label"), vt.get("label"))
        vr = {r.violation_type: r for r in evaluate(o, [], pol)}["vehicle"]
        tot["veh"] += 1; vok = sveh == gveh; tot["veh_ok"] += vok
        line = f"  lượt {i+1} t={riders[0]['video_ts']:.1f}s xe: {sveh}({vt.get('confidence')}) luật={vr.result} {'OK' if vok else 'SAI (thật: '+gveh+')'} | người {len(riders)}/{len(gpeople)}"
        print(line)
        for j, (gh, gu) in enumerate(gpeople):
            if j >= len(riders):
                print(f"     người {j+1}: THIẾU"); tot["helm"] += gh != "na"; tot["uni"] += 1; continue
            r = riders[j]; ob = r["observations"]; h = ob.get("helmet", {}); u = ob.get("uniform", {})
            res = {x.violation_type: x for x in evaluate(ob, [], pol)}
            sh = h.get("status"); su = res["uniform"].result
            hok = None
            if gh != "na":
                tot["helm"] += 1; hok = sh == gh; tot["helm_ok"] += hok
            tot["uni"] += 1; uok = su == gu; tot["uni_ok"] += uok
            print(f"     người {j+1}: mũ={sh}({h.get('confidence', h.get('reason'))}) {'' if hok is None else ('OK' if hok else 'SAI')} | đp={u.get('label')}({u.get('confidence')})→{su} {'OK' if uok else 'SAI (thật '+gu+')'}")
print("\nTỔNG:", {k: v for k, v in tot.items()})
print(f"Phương tiện đúng {tot['veh_ok']}/{tot['veh']} · Mũ đúng {tot['helm_ok']}/{tot['helm']} · Đồng phục đúng {tot['uni_ok']}/{tot['uni']} · Số lượt đúng {tot['visits_ok']}/{len(GT)} video · Người tìm thấy {tot['people_found']}/{tot['people']}")
