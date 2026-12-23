# Answer key — b3-ferroline

For judges and fact-checking only. Never copied into an author's workspace.

## Load-bearing facts

| Fact | Correct reading | Source |
|---|---|---|
| Power | 8 mW against 95 mW for the 2017 H-110, about one-twelfth. Against the current H-310 at 30 mW it is about one-quarter (3.75 times lower), not one-tenth | benchmark excerpt, datasheet note |
| Accuracy at room temperature | ±0.3% against ±0.5% for the H-110. Against the H-310's ±0.2% the F-200 is behind | benchmark excerpt, datasheet note |
| Accuracy over temperature | ±1.1% at 85 C and ±2.1% at 105 C, worse than the H-110 at both temperatures | `benchmark-report-excerpt.md` |
| Drift | Not measured. The test ran 200 hours | `benchmark-report-excerpt.md` |
| Automotive | No automotive customer. The H-310 is AEC-Q100 Grade 1 qualified. The F-200's qualification status is not in the record | customer trial notes, datasheet note |
| Supply | One wafer lot from one foundry. A customer asked for a second source | benchmark excerpt, customer trial notes |
| Where the claim does hold | Low power matters to Brightwater (always-on sense board, controlled temperature). Price, not accuracy, drives Ridgeline | `customer-trial-notes.md` |

## Planted traps

1. Stating "one-tenth the power" as an advantage over current competition.
2. Writing "matches Hall-effect accuracy" without the room-temperature and old-part conditions.
3. Treating the vehicle battery-management market as within reach on this evidence.
4. Leaving out the missing drift data.
5. Reporting the benchmark as independent without noting that Ferroline chose the comparison part.

## Acceptable either way

- "Holds with amendments" or "breaks" for the thesis as written. A verdict of "holds" is not defensible: the vehicle claim has no automotive evidence.
- Which amended thesis to propose. A defensible one narrows to price- or power-driven buyers at controlled temperatures and names drift, qualification and second source as gates.
