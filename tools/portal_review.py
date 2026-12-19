"""Validate independent room annotations and package a self-contained local review."""
import base64
from collections import Counter
from hashlib import sha256
from itertools import combinations
import json
from pathlib import Path

from navigation_builder.dataset import Dataset, tiles
from navigation_builder.geometry import extract
from navigation_builder.reachability import Isolation, environment_case
from tools.portal_pilot import REPEAT, ROOT

MODELS = {"luna": "gpt-6-luna", "terra": "gpt-6.1-terra", "sol": "gpt-6.2-sol"}
# Independent visual hypotheses fixed before reading the three reviewers. Not gameplay truth.
VISUAL = {
    "01": {"AB": "杆接左侧下口，横穿地面", "AC": "从右侧到左下竖杆", "BC": "两口均有杆通往同一地面"},
    "10": {"AB": "沿下面相连的窄道绕行，两侧均有杆"},
    "13": {"AB": "沿地面越过矮坡，从单向平台下穿"},
    "14": {"AB": "斜坡经中央单向板下接底道"},
    "15": {"AB": "上层接右侧横杆和竖杆"},
    "22": {"AB": "两侧窄道在中央汇合，右侧有竖杆"},
    "27": {"AB": "底口单向板接右侧坡面"},
    "35": {"AB": "短通道内只有矮台阶和缓坡"},
    "55": {"AB": "下方通道接右下竖杆"},
    "59": {"BC": "下半部曲折窄道相通"},
}


def read(path):
    return path.read_text(encoding="utf-8-sig")


def answers(path, cases):
    expected = {(c["id"], a["id"]+b["id"]) for c in cases for a,b in combinations(c["ports"],2)}
    results = {}
    for line in read(path).splitlines():
        if not line.strip():
            continue
        idx, pair, votes, reason = line.strip().split(maxsplit=3)
        if (idx,pair) not in expected or len(votes)!=2 or set(votes)-set("EMHCXU"):
            raise ValueError(f"{path}: invalid or duplicate line {line}")
        expected.remove((idx,pair))
        for direction, vote in zip((pair, pair[::-1]), votes):
            results[idx,direction] = [vote,reason]
    if expected:
        raise ValueError(f"{path}: missing {sorted(expected)}")
    return results


def components(room):
    # Generous connectivity, including diagonal contacts and all local pipe traces.
    free = {p for p,t in tiles(room.terrain).items() if t.terrain != 1}
    pipes = {}
    for p in room.terrain["shortcuts"]:
        if p["kind"]=="normal":
            a,b = tuple(p["start"]),tuple(p["end"])
            pipes.setdefault(a,set()).add(b)
            pipes.setdefault(b,set()).add(a)
    zones = {}
    while free:
        origin = free.pop()
        queue = [origin]
        while queue:
            x,y = queue.pop()
            zones[x,y] = origin
            near = {(i,j) for i in range(x-1,x+2) for j in range(y-1,y+2)}
            for p in (near | pipes.get((x,y), set())) & free:
                free.remove(p)
                queue.append(p)
    return zones


def reference(c, ds):
    room = ds.room(c["key"])
    if c["terrain"]!=room.instance["terrain"]:
        raise ValueError("Sample terrain changed")
    g = extract(room.terrain)
    proof = Isolation(g)
    zones = components(room)
    c["nonstandard"] = environment_case(room)[1]
    result = {}
    for a,b in combinations(c["ports"],2):
        src,dst = tuple(a["tile"]),tuple(b["tile"])
        pair = a["id"]+b["id"]
        if proof.evidence(src,dst):
            tag = "sealed"
        elif zones[src]!=zones[dst]:
            tag = "split"
        else:
            tag = VISUAL.get(c["id"],{}).get(pair)
        for direction in (pair,pair[::-1]):
            result[direction] = tag
    return result


def band(code):
    return "P" if code in "EMH" else code


def build():
    data = json.loads(read(ROOT/"cases.json"))
    ds = Dataset("runtime/navigation-builder/phase0")
    cases = data["cases"]
    if data["snapshot"] != ds.manifest["content_sha256"]:
        raise ValueError("Trial snapshot changed")
    runs = {m:answers(ROOT/f"{m}.txt",cases) for m in MODELS}
    subset = [c for c in cases if c["id"] in REPEAT]
    repeats = {m:answers(ROOT/"repeat"/f"{m}.txt",subset) for m in MODELS}
    prompt = read(ROOT/"prompt.txt")
    inputs = read(ROOT/"inputs.txt").splitlines()
    if read(ROOT/"repeat"/"prompt.txt")!=prompt or read(ROOT/"repeat"/"inputs.txt").splitlines()!=[
        inputs[int(i)-1] for i in REPEAT
    ]:
        raise ValueError("Repeat prompt or inputs do not match")
    for c in cases:
        name = c["id"]+".png"
        raw = (ROOT/"maps"/name).read_bytes()
        c["image"]["sha256"] = sha256(raw).hexdigest()
        if c in subset and (ROOT/"repeat"/"maps"/name).read_bytes()!=raw:
            raise ValueError(f"Repeat map mismatch: {name}")
    revision = sha256((json.dumps(data,sort_keys=True)+prompt).encode()).hexdigest()
    data.update(models=MODELS, revision=revision, prompt=prompt, profile="white-static-v1")
    counts = Counter()
    metrics = {m:Counter() for m in MODELS}
    for c in cases:
        ref = reference(c,ds)
        c["directions"] = {}
        for direction, tag in ref.items():
            k = c["id"],direction
            votes = {m:r[k] for m,r in runs.items()}
            second = {m:r[k] for m,r in repeats.items() if k in r}
            codes = {v[0] for v in votes.values()}
            bands = {band(code) for code in codes}
            conflict = len(bands)>1
            counts["total"] += 1
            counts["same_status"] += not conflict
            counts["same_grade"] += len(codes)==1
            counts["unanimous_pass"] += bands=={"P"}
            counts["direct_conflict"] += {"P","X"}<=bands
            counts["shared_miss"] += tag in ("sealed","split") and bands=={"P"}
            reference_group = tag if tag in ("sealed","split") else "visual" if tag else "other"
            counts[reference_group] += 1
            c["directions"][direction] = dict(votes=votes, repeat=second, ref=tag, conflict=conflict)
            for m,(vote,_) in votes.items():
                row = metrics[m]
                row[band(vote)] += 1
                row[reference_group+"_"+band(vote)] += 1
                if m in second:
                    row["repeat"] += 1
                    row["stable_status"] += band(vote)==band(second[m][0])
                    row["stable_grade"] += vote==second[m][0]
    data.update(counts=counts,metrics=metrics)
    (ROOT/"results.json").write_text(json.dumps(data,ensure_ascii=False,indent=1),encoding="utf8")
    for c in cases:
        c["png"] = base64.b64encode((ROOT/"maps"/(c["id"]+".png")).read_bytes()).decode()
    payload = json.dumps(data,ensure_ascii=False,separators=(",",":")).replace("<",r"\u003c")
    html = read(Path(__file__).with_name("portal_review.html")).replace("/*RESULTS*/",payload)
    (ROOT/"review.html").write_text(html,encoding="utf8")
    print(dict(counts))
    for m in MODELS:
        print(m, dict(metrics[m]))


if __name__ == "__main__":
    build()
