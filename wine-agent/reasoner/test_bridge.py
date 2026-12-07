"""Read-only integration checks against the delivered synthetic CSV snapshot."""
import csv
import hashlib
import json
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT.parent.parent / "winetestdb"
OWL = ROOT.parent.parent / "WineLearning.owl"
BASE = "https://example.org/wine-learning#"

def csv_rows(name):
    with (DATA / "csv" / (name + ".csv")).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

def build_facts():
    tables = {name: csv_rows(name) for name in ("wines", "wineries", "regions", "grape_varieties", "foods", "wine_colors", "wine_bodies", "wine_sugars", "wine_grapes", "wine_regions", "wine_food_pairings")}
    facts = []
    def typ(s, c): facts.append({"kind": "type", "subject": s, "class": c})
    def obj(s, p, o): facts.append({"kind": "object", "subject": s, "property": p, "object": o})
    def data(s, p, value, datatype):
        if value != "": facts.append({"kind": "data", "subject": s, "property": p, "value": value, "datatype": datatype})
    indexes = {}
    for table, cls in {"wines": "Wine", "wineries": "Winery", "regions": "Region", "grape_varieties": "GrapeVariety", "foods": "Food", "wine_colors": "WineColor", "wine_bodies": "WineBody", "wine_sugars": "WineSugar"}.items():
        indexes[table] = {}
        for row in tables[table]:
            indexes[table][row.get("id", row.get("code"))] = row["ontology_iri"]
            typ(row["ontology_iri"], row["food_type"] if table == "foods" else cls)
    for row in tables["wines"]:
        s = row["ontology_iri"]
        for col, table, prop in [("winery_id", "wineries", "hasMaker"), ("color_code", "wine_colors", "hasColor"), ("body_code", "wine_bodies", "hasBody"), ("sugar_code", "wine_sugars", "hasSugar")]:
            if row[col]: obj(s, prop, indexes[table][row[col]])
        for col, prop, dtype in [("wine_name", "wineName", "string"), ("vintage_year", "vintageYear", "integer"), ("alcohol_percent", "alcoholPercent", "decimal")]:
            data(s, prop, row[col], dtype)
    for row in tables["regions"]:
        if row["parent_region_id"]: obj(row["ontology_iri"], "regionWithin", indexes["regions"][row["parent_region_id"]])
    for table, target, col, prop in [("wine_grapes", "grape_varieties", "grape_id", "madeFromGrape"), ("wine_regions", "regions", "region_id", "hasRegion"), ("wine_food_pairings", "foods", "food_id", "pairsWellWith")]:
        for row in tables[table]: obj(indexes["wines"][row["wine_id"]], prop, indexes[target][row[col]])
    return facts, tables

def main():
    facts, tables = build_facts()
    stderr = (ROOT / "test_stderr.log").open("w", encoding="utf-8")
    child = subprocess.Popen(["java", "-Xmx1024m", "-Dfile.encoding=UTF-8", "-cp", str(ROOT / "classes") + ";" + str(ROOT / "lib" / "*"), "WineReasonerBridge"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr, text=True, encoding="utf-8", bufsize=1)
    report = []
    def call(action, **params):
        start = time.monotonic()
        child.stdin.write(json.dumps({"id": action, "action": action, **params}, ensure_ascii=False) + "\n")
        child.stdin.flush()
        response_line = child.stdout.readline()
        if not response_line: raise AssertionError("Java bridge exited: " + (ROOT / "test_stderr.log").read_text(encoding="utf-8"))
        response = json.loads(response_line)
        if not response["ok"]: raise AssertionError(response)
        report.append({"action": action, "expression": params.get("expression"), "elapsed_seconds": round(time.monotonic() - start, 3)})
        return response["result"]
    try:
        call("ping")
        loaded = call("load", ontology_path=str(OWL), facts=facts)
        assert loaded["consistent"] and len(loaded["classes"]) == 17
        assert loaded["ontology_hash"] == hashlib.sha256(OWL.read_bytes()).hexdigest()
        assert loaded["instance_count"] == 2509
        print("LOAD", loaded["instance_count"], loaded["fact_count"], loaded["elapsed_ms"], "ms", flush=True)
        tests = json.loads((DATA / "test_cases.json").read_text(encoding="utf-8"))
        exprs = {"red_wines": "RedWine", "french_wines": "FrenchWine", "seafood_pairings": "SeafoodPairedWine", "learning_winery": "Wine and (hasMaker value LearningWinery)", "full_red_france": "FrenchWine and FullBodiedRedWine"}
        wine_by_iri = {r["ontology_iri"]: int(r["id"]) for r in tables["wines"]}
        for tc in tests:
            print("CASE", tc["name"], flush=True)
            if tc["name"] not in exprs: continue
            result = call("query", expression=exprs[tc["name"]])
            actual = sorted(wine_by_iri[iri] for iri in result["instances"])
            assert actual == tc["expected_ids"], (tc["name"], actual, tc["expected_ids"])
            print("PASS", tc["name"], result["count"], result["elapsed_ms"], "ms", flush=True)
        result = call("inspect", subject=BASE + "DemoRed2022")
        assert "FrenchWine" in result["inferred_types"]
        assert BASE + "France" in result["inferred_object_values"]["hasRegion"]
        inverse = call("query", expression="Winery and (produces value DemoRed2022)")
        assert inverse["instances"] == [BASE + "LearningWinery"]
        unknown = call("inspect", subject=BASE + "UnspecifiedWine")
        assert "Wine" in unknown["inferred_types"] and "RedWine" not in unknown["inferred_types"]
        # Confirm invalid requests are handled without killing the bridge.
        child.stdin.write('{"id":"bad","action":"query","expression":"MadeUpClass"}\n')
        child.stdin.flush()
        assert not json.loads(child.stdout.readline())["ok"]
        call("ping")
        # Add a genuinely new class to a disposable ontology, without any SQL or Java code change.
        added = '''<owl:Class rdf:about="https://example.org/wine-learning#FrenchDryWine"><owl:equivalentClass><owl:Class><owl:intersectionOf rdf:parseType="Collection"><rdf:Description rdf:about="https://example.org/wine-learning#FrenchWine"/><rdf:Description rdf:about="https://example.org/wine-learning#DryWine"/></owl:intersectionOf></owl:Class></owl:equivalentClass></owl:Class>'''
        modified_owl = ROOT / "test_new_class.owl"
        modified_owl.write_text(OWL.read_text(encoding="utf-8").replace("</rdf:RDF>", added + "</rdf:RDF>"), encoding="utf-8")
        updated = call("load", ontology_path=str(modified_owl), facts=facts)
        assert len(updated["classes"]) == 18 and updated["ontology_hash"] != loaded["ontology_hash"]
        new_class = call("query", expression="FrenchDryWine")
        independent_expression = call("query", expression="FrenchWine and DryWine")
        assert new_class["instances"] == independent_expression["instances"] and new_class["count"] > 0
        print("PASS new OWL class without code changes", new_class["count"], flush=True)
        conflicting_facts = facts + [{"kind":"object", "subject":BASE + "DemoRed2022", "property":"hasColor", "object":BASE + "White"}]
        conflict = call("load", ontology_path=str(OWL), facts=conflicting_facts)
        assert conflict["consistent"] is False
        print("PASS inconsistency detected", flush=True)
        (ROOT / "validation_report.json").write_text(json.dumps({"passed": True, "ontology_hash": loaded["ontology_hash"], "fact_count": loaded["fact_count"], "instance_count": loaded["instance_count"], "checks": report}, ensure_ascii=False, indent=2), encoding="utf-8")
        print("ALL CHECKS PASSED", flush=True)
    finally:
        child.stdin.close()
        try: child.wait(timeout=5)
        except subprocess.TimeoutExpired: child.kill()
        stderr.close()

if __name__ == "__main__": main()
