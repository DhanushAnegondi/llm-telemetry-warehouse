import json
import sys

dash, start, end, runs = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
d = json.load(open(dash))
print("\\timing on")
print("\\o /dev/null")
for p in d["panels"]:
    for t in p.get("targets", []):
        sql = t["rawSql"].replace("$__timeFrom()", f"'{start}'").replace("$__timeTo()", f"'{end}'")
        for i in range(runs):
            print(f"\\echo panel {p['id']} run {i}")
            print(sql.rstrip().rstrip(";") + ";")
