"""Guardrail regression tests (no database). Run: python .claude/skills/data-analysis/scripts/test_guardrails.py
Exit code 1 if any case behaves differently than expected. Run after ANY change to run_query.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_query import validate  # noqa: E402

S = {"sgh-ocr-correspondence-htrx"}
T = "`sgh-ocr-correspondence-htrx`"
J = f"FROM {T}.a x JOIN {T}.b y ON x.file_name = y.file_name AND x.visit_number = y.visit_number"

BLOCKED = {
    "delete": f"DELETE FROM {T}.a",
    "multi statement": f"SELECT COUNT(*) FROM {T}.a; DROP TABLE x",
    "select *": f"SELECT * FROM {T}.a",
    "system schema": "SELECT COUNT(*) FROM information_schema.tables",
    "other schema": "SELECT COUNT(*) FROM `other`.a",
    "phi column selected": f"SELECT patient_last_name, COUNT(*) FROM {T}.a GROUP BY 1",
    "phi column in ON": f"SELECT COUNT(*) FROM {T}.a x JOIN {T}.b y ON x.patient_last_name = y.patient_last_name",
    "dob in ON": f"SELECT COUNT(*) FROM {T}.a x JOIN {T}.b y ON x.dob = y.dob",
    "visit_number selected": f"SELECT x.visit_number, COUNT(*) {J} GROUP BY x.visit_number",
    "visit_number in WHERE": f"SELECT COUNT(*) {J} WHERE x.visit_number = 5",
    "visit_number group by": f"SELECT COUNT(*) {J} GROUP BY x.visit_number",
    "visit_number order by": f"SELECT COUNT(*) c {J} ORDER BY x.visit_number",
    "visit_number only after ON paren": f"SELECT COUNT(*) FROM {T}.a x JOIN {T}.b y ON (x.id = y.id) AND x.visit_number = 1",
    "icn selected": f"SELECT x.icn, COUNT(*) FROM {T}.a x GROUP BY x.icn",
    "icn value match with wildcard": f"SELECT COUNT(*) FROM {T}.a x WHERE x.icn = 'ABC%'",  # plain literal matches are allowed since 2026-11-09 (icn match cases)
    "icn like": f"SELECT COUNT(*) FROM {T}.a x WHERE x.icn LIKE 'A%'",
    "icn compared to column": f"SELECT COUNT(*) FROM {T}.a x WHERE x.icn = x.file_name",
    "icn in ON": f"SELECT COUNT(*) FROM {T}.a x JOIN {T}.b y ON x.icn = y.icn",
    "icn length": f"SELECT COUNT(*) FROM {T}.a x WHERE LENGTH(x.icn) > 3",
    "icn presence plus like": f"SELECT COUNT(*) FROM {T}.a x WHERE x.icn IS NOT NULL AND x.icn LIKE 'ABC%'",
    "data_value selected": f"SELECT x.data_value, COUNT(*) FROM {T}.a x GROUP BY x.data_value",
    "data_value json_extract": f"SELECT JSON_EXTRACT(x.data_value, '$.icn'), COUNT(*) FROM {T}.a x GROUP BY 1",
    "data_value json_keys": f"SELECT JSON_KEYS(x.data_value), COUNT(*) FROM {T}.a x GROUP BY 1",
    "data_value nested path (value)": f"SELECT COUNT(*) FROM {T}.a x WHERE JSON_CONTAINS_PATH(x.data_value, 'one', '$.icn.new_value')",
    "data_value wildcard path": f"SELECT COUNT(*) FROM {T}.a x WHERE JSON_CONTAINS_PATH(x.data_value, 'one', '$.*')",
    "data_value like": f"SELECT COUNT(*) FROM {T}.a x WHERE x.data_value LIKE '%ABC%'",
    "data_value key test plus value": f"SELECT COUNT(*) FROM {T}.a x WHERE JSON_CONTAINS_PATH(x.data_value, 'one', '$.icn') AND x.data_value LIKE '%A%'",
    "data_value in ON": f"SELECT COUNT(*) FROM {T}.a x JOIN {T}.b y ON x.data_value = y.data_value",
    "log search value path": f"SELECT COUNT(*) FROM {T}.a x WHERE JSON_SEARCH(x.data_value, 'one', 'ABC', NULL, '$[*].new_value') IS NOT NULL",
    "log search any path": f"SELECT COUNT(*) FROM {T}.a x WHERE JSON_SEARCH(x.data_value, 'all', 'ABC') IS NOT NULL",
    "log search wildcard value": f"SELECT COUNT(*) FROM {T}.a x WHERE JSON_SEARCH(x.data_value, 'one', '%', NULL, '$[*].field_key') IS NOT NULL",
    "log search plus value": f"SELECT COUNT(*) FROM {T}.a x WHERE JSON_SEARCH(x.data_value, 'one', 'icn', NULL, '$[*].field_key') IS NOT NULL AND x.data_value LIKE '%A%'",
    "icn like literal": f"SELECT COUNT(*) FROM {T}.a x WHERE x.icn LIKE 'AB%'",
    "icn in list": f"SELECT COUNT(*) FROM {T}.a x WHERE x.icn IN ('ABC123', 'DEF456')",
    "icn match wildcard literal": f"SELECT COUNT(*) FROM {T}.a x WHERE x.icn = 'AB%'",
    "icn match function": f"SELECT COUNT(*) FROM {T}.a x WHERE UPPER(x.icn) = 'ABC123'",
    "icn match selected": f"SELECT x.icn, SUM(x.icn = 'ABC123') FROM {T}.a x GROUP BY x.icn",
    "icn match too short": f"SELECT COUNT(*) FROM {T}.a x WHERE x.icn = 'AB'",
    "icn match 61 literals": "SELECT " + ", ".join(f"SUM(x.icn = 'ABC{i:03d}')" for i in range(61)) + f" FROM {T}.a x",
    "icn match not aggregate": f"SELECT x.file_name FROM {T}.a x WHERE x.icn = 'ABC123'",
    "no aggregate": f"SELECT x.id FROM {T}.a x JOIN {T}.b y ON x.id = y.id",
    "into outfile": f"SELECT COUNT(*) FROM {T}.a INTO OUTFILE 'x'",
}
ALLOWED = {
    "visit_number as join key": f"SELECT COUNT(*) {J}",
    "join key + normal where/group": f"SELECT x.file_name, COUNT(*) c {J} WHERE x.file_name <> 'a' GROUP BY x.file_name",
    "icn is not null": f"SELECT COUNT(*) FROM {T}.a x WHERE x.icn IS NOT NULL",
    "icn blank test": f"SELECT SUM(x.icn = '' OR x.icn IS NULL OR x.icn = 'null') c FROM {T}.a x",
    "icn presence grouped": f"SELECT x.file_name, SUM(icn IS NULL) c FROM {T}.a x GROUP BY x.file_name",
    "log field changed flag": f"SELECT SUM(JSON_CONTAINS_PATH(h.data_value, 'one', '$.icn')) c FROM {T}.a h",
    "log field changed grouped": f"SELECT h.validation_type, SUM(JSON_CONTAINS_PATH(data_value, 'one', '$.payment_code', '$.remark_desc')) c FROM {T}.a h GROUP BY h.validation_type",
    "log field name search": f"SELECT SUM(JSON_SEARCH(h.data_value, 'one', 'icn', NULL, '$[*].field_key') IS NOT NULL) c FROM {T}.a h",
    "icn match count": f"SELECT SUM(x.icn = 'ABC123') c FROM {T}.a x",
    "icn match per page": f"SELECT x.file_name, SUM(x.icn = 'ABC-123 4') m, SUM(x.icn IS NOT NULL) p FROM {T}.a x GROUP BY x.file_name",
    "plain aggregate":f"SELECT COUNT(*) FROM {T}.a",
}

fails = []
for name, sql in BLOCKED.items():
    if not validate(sql, S):
        fails.append(f"SHOULD BLOCK: {name}")
for name, sql in ALLOWED.items():
    errs = validate(sql, S)
    if errs:
        fails.append(f"SHOULD ALLOW: {name} -> {errs}")
print(f"{len(BLOCKED)} blocked cases + {len(ALLOWED)} allowed cases checked")
print("FAIL:\n - " + "\n - ".join(fails) if fails else "PASS: guardrails behave as designed")
sys.exit(1 if fails else 0)
