# Trade-Based Money Laundering Signal System

Upload raw customs declaration data. The four-stage signaling process runs, and
you download two files: the corroborated (tier 2) alarms and the uncorroborated
(tier 1) alarms, each as full transactional data with the signal columns added.

## In-app documentation

The **Documentation** dropdown in the header opens two panels:

- **Format of Input File** — required columns with types, descriptions and examples; what happens
  to imperfect rows; and a download button for a template CSV with the correct headers.
- **Signal Details** — a plain-language explanation of each signal with diagrams, the equations,
  and two charts showing measured fraud rates by tier and by signal combination.

## Run it

```bash
pip install -r requirements.txt
python app.py
```

Open <http://127.0.0.1:5000>.

## Files

| File | What it is |
|---|---|
| `tbml_pipeline.py` | The four-stage process. Pure pandas, no web code. Import and call it directly if you want to run the analysis by hand. |
| `app.py` | The Flask interface. Upload page, processing, downloads. |
| `requirements.txt` | flask, pandas, numpy, scikit-learn |

Running the pipeline on its own:

```python
import tbml_pipeline as tp
df     = tp.read_declarations("declarations.csv")
scored = tp.run(df)
print(tp.summarise(scored))
tp.tier_table(scored, 2).to_csv("tier2_corroborated.csv", index=False)
tp.tier_table(scored, 1).to_csv("tier1_uncorroborated.csv", index=False)
```

## Input the file must contain

These six columns are required. Everything else in your file is carried through
to the output untouched.

| Column | Used for |
|---|---|
| `HS6 Code` | Product line, for the stage A peer group and the stage B product mass |
| `Flow` | Import or Export, part of the stage A peer group |
| `Net Mass` | Denominator of the unit value |
| `Item Price` | Declared value. Drives stages A, B and M |
| `Partner Country` | Stages B and C |
| `Country of Consignment` | Stage C routing test |

Encodings are handled automatically (UTF-8, UTF-8 with BOM, Latin-1), which
matters because customs exports often carry Latin-1 characters in description
fields.

## The four stages

**A — unit-value deviation.** How far the declared value per kilogram sits from
its peer median, in robust standard deviations, two-sided.

```
A = | ln u − med(ln u) | / (1.4826 · max(MAD, δ))
```

Computed inside an HS6 × flow stratum with at least five peers. Where a product
line has fewer, stage A abstains for that declaration and the anomaly score is
averaged over the pathways that could be assessed.

**B — gravity deviation.** A gravity equation predicts corridor flow from
partner mass and product mass; the prediction is divided down to a per
declaration figure and the declaration is scored against it.

```
ln X̂_cp = β₀ + β₁ ln Y_c + β₂ ln Y_p
B        = ln v − ln( X̂_cp / n_cp )
```

**C — routing exposure.** A count over the declared country triple.

```
C = 1[partner ∈ S] + 1[consignment ∈ S] + 1[partner ≠ consignment]
```

`S` is `SECRECY_JURISDICTIONS` in `tbml_pipeline.py`. Edit that set to match your
own risk policy. Country of **origin** is deliberately not used: origin differing
from consignment describes ordinary processing trade and carries no information.

**M — materiality.** The percentile rank of declared value. It orders
declarations inside a tier and never promotes one across tiers.

## How the queue is ordered

```
tier     = min( A fired + B fired + C fired , 2 )
anomaly  = mean of the percentile ranks of the assessable pathways
priority = anomaly × materiality

sort by: tier descending, then priority descending
```

The ordering is lexicographic. A declaration with the highest priority in the
whole file still ranks below every corroborated declaration, because tier is the
first sort key. That is the point of the design: economic weight orders, it does
not admit.

## Output

Two CSVs, named after your uploaded file:

- `<name>_tier2_corroborated.csv` — two or three pathways fired
- `<name>_tier1_uncorroborated.csv` — exactly one pathway fired

Tier 0 is not written, since those declarations have no pathway firing.

Each file carries the signal columns first, then every column from your original
upload:

| Column | Meaning |
|---|---|
| `rank` | Position in the full ranked queue |
| `tier_label` | `2 - corroborated` or `1 - uncorroborated` |
| `fired_labels` | Which pathways fired, e.g. `A · C` |
| `pathways_fired` | 0 to 3 |
| `pathways_assessable` | How many could be computed at all. Below 3 means a pathway abstained |
| `anomaly` | Mean percentile over the assessable pathways |
| `M_materiality` | Percentile rank of declared value |
| `priority` | anomaly × materiality |
| `A_score`, `B_score`, `C_score` | Raw stage scores. `A_score` is blank where it abstained |
| `A_peers` | Comparable declarations available to stage A |
| `unit_value_per_kg` | Declared value ÷ net mass |

The Download button fetches both files. If your browser blocks the second
download, use the zip link underneath.

## Parameters

At the top of `tbml_pipeline.py`:

| Name | Default | What it does |
|---|---|---|
| `FIRE_PCT` | `0.90` | Percentile above which a continuous pathway fires |
| `MIN_PEERS` | `5` | Minimum comparable declarations for stage A |
| `DELTA` | `0.05` | Log-space floor on the scale estimate, so a degenerate stratum cannot divide by zero |
| `SECRECY_JURISDICTIONS` | 18 ISO codes | The stage C jurisdiction set |

`FIRE_PCT` is a resourcing decision as much as a statistical one: it sets how
many declarations reach each tier, and therefore how many leads your analysts
receive.

## Notes

Jobs are written to a temporary folder and removed when the server stops. Nothing
is persisted between runs, and no uploaded data leaves the machine.

The upload cap is 256 MB, set in `app.py`.
