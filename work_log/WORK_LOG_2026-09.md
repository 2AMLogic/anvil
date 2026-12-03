# Work Log Archive — 2026-09

Sections moved byte-for-byte from [WORK_LOG.md](../WORK_LOG.md) by `loom-daemon work-docs archive`.

### 2026-09-30

- **PR #1343**: fix: raise consumer pyproject setuptools floor to match source (>=84.0.0)
- **Issue #1333** (closed): installer consumer pyproject still requires setuptools>=68 while the source requires >=84
- **PR #1342**: fix(audience_check): drop bare "via" from the dependency vocabulary
- **Issue #1341** (closed): audience_check: dependency vocabulary suppresses ordinary "available via <link>" phrasings
- **Issue #1339** (closed): loom-daemon pr-queue subcommand missing from installed binary — blocks Judge/Doctor/Champion PR discovery
- **PR #1340**: fix(audience_check): stop offering a dependency link as the candidate repo
- **Issue #1329** (closed): audience_check: a dependency link inside the availability section is offered as the candidate repo URL
- **PR #1338**: fix: load longtable/array/calc before caption in anvil-paper.cls
- **Issue #1328** (closed): anvil-paper.cls loads caption before longtable; pandoc longtables fail with "No counter 'none' defined"
- **PR #1337**: fix: convert a corrupt _review.json into a parse_error finding (#1335)
- **Issue #1335** (closed): check_review_dir's documented no-crash contract does not cover a corrupt _review.json (JSONDecodeError / AttributeError)
- **PR #1336**: fix: add points:1/2/3/5/8/13 labels to the repo's label set
- **Issue #1331** (closed): Points-estimate labels (points:1/2/3/5/8/13) don't exist in this repo's label set
- **PR #1334**: fix(lib): stop warning on paper-review's canonical prose + _review.json co-write
- **Issue #1327** (closed): paper-review writes both _review.json and legacy prose files, so load_review warns on its own canonical output
- **PR #1330**: chore(deps): raise pydantic, pyyaml and numpy floors through to the consumer pyproject
- **PR #1194**: chore(deps-dev): update setuptools requirement from >=68 to >=84.0.0
- **PR #1196**: chore(deps-dev): update pytest requirement from >=7.4 to >=9.1.1
- **PR #1191**: chore(deps): bump actions/checkout from 4 to 7 in the github-actions group across 1 directory

### 2026-09-29

- **Issue #1322** (closed): paper-review: audience-irrelevant governance notes and private/relative artifact pointers pass all critics; no operator revise path after READY
- **PR #1325**: feat(paper): audience-fit pre-flight, artifact link hygiene, and post-READY operator feedback
- **Issue #1320** (closed): install.sh records the new version while skipping consumer-modified skill files
- **PR #1324**: fix: surface per-skill install staleness at the two "am I current" read sites (#1320)

### 2026-09-28

- **Issue #1321** (closed): slide-content-overflow measures full-width even on bg right/left slides
- **PR #1323**: fix: slide-content-overflow measures bg right/left slides by actual text-column width

### 2026-09-16

- **Issue #1270** (closed, not planned): loom-worker-1: peer-coordination DEGRADED flapping ~21x/21h, stuck at 0/3 recovery (checkout 60 commits stale + RAM-throttled-dispatch correlation)
- **Issue #1318** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)

### 2026-09-15

- **Issue #1198** (closed): essay-review: cross-version claim ledger so review passes batch inherited-text checks instead of trickling them
- **PR #1317**: feat(essay): implement cross-version claim ledger for review/revise (#1198)
- **PR #1316**: docs(essay): resolve claim-ledger design questions for #1198 (decision record)
- **Issue #888** (closed): review loop has no lookahead and no cross-version claim ledger — each round's fix creates the next round's defect

### 2026-09-14

- **Issue #1315** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1314** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)

### 2026-09-13

- **Issue #1313** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1312** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1311** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)

### 2026-09-12

- **Issue #1310** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1309** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1308** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)

### 2026-09-11

- **Issue #1307** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1306** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)

### 2026-09-07

- **Issue #1304** (closed): Champion digest-issue lookup orphans pre-#7020 digest issues without the marker
- **PR #1305**: fix(champion): add digest-issue lookup fallback for pre-marker digests
- **Issue #1211** (closed, not planned): Champion: Merge-Risk Hold Digest

### 2026-09-05

- **Issue #1303** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1302** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1301** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1300** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1299** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1298** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1297** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1296** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1295** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1294** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1293** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)

### 2026-09-04

- **Issue #1292** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1291** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1290** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1289** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1288** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1287** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1286** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1285** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1284** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1283** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1282** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1281** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1280** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1279** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)

### 2026-09-03

- **Issue #1278** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1277** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1276** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1275** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1274** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1273** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1272** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1271** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1269** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1268** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)

### 2026-09-02

- **Issue #1267** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1266** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1265** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1264** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1263** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1262** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1261** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1260** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1259** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1258** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1257** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1256** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1254** (closed): loom-daemon-watchdog.sh's peer-coordination DEGRADED issue template may assert stale FROZEN reclamation behavior
- **Issue #1255** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1253** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1252** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1251** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1250** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1249** (closed, not planned): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1248** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1247** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)

### 2026-09-01

- **Issue #1246** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1245** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1244** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1243** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1242** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1241** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1240** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1239** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1238** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1237** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)
- **Issue #1236** (closed): peer-claim coordination is DEGRADED on ip-172-31-74-176 (#6157 Layer 3)

