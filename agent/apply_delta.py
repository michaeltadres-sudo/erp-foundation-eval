"""Apply one queue run's change (agent/run_queue.py writes /tmp/queue_delta.json) onto the current main checkout."""
import json, sys
d = json.load(open(sys.argv[1])); Q = "agent/queue.json"; S = "agent/spend.json"
q = json.load(open(Q)); spend = json.load(open(S))
ids = [t["id"] for t in q["tasks"]]
t = d["task"]
if t["id"] in ids:
    q["tasks"][ids.index(t["id"])] = t
ins = d.get("inserted")
if ins:
    new = [x for x in ins["items"] if x["id"] not in ids]
    ids = [x["id"] for x in q["tasks"]]
    at = ids.index(ins["before"]) if ins.get("before") in ids else len(q["tasks"])
    q["tasks"][at:at] = new
spend[d["today"]] = round(spend.get(d["today"], 0) + d["cost"], 4); spend["total"] = round(spend.get("total", 0) + d["cost"], 4)
json.dump(q, open(Q, "w"), ensure_ascii=False, indent=1); json.dump(spend, open(S, "w"), indent=1)
print("applied", t["id"], "status", t["status"], "inserted", [x["id"] for x in (ins or {}).get("items", [])])
