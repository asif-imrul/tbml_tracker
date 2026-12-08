"""
Four-stage signaling process for trade-based money laundering targeting.

Layer 1 (anomaly evidence)
    A  unit-value deviation   | ln u - med(ln u) | / (1.4826 * max(MAD, delta))
    B  gravity deviation      ln v - ln( Xhat_cp / n_cp )
    C  routing exposure       1[partner in S] + 1[consignment in S] + 1[partner != consignment]

    tier = min( 1[A fires] + 1[B fires] + 1[C fires], 2 )

Layer 2 (investigation priority)
    M        = rank(v) / n
    priority = anomaly * M

Ordering is lexicographic: tier descending, then priority descending.
Materiality orders inside a tier and never promotes across tiers.

Pure pandas. No Flask, no I/O beyond what the caller passes in.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression

# ---------------------------------------------------------------- parameters

FIRE_PCT = 0.90   # a continuous pathway fires above this percentile
MIN_PEERS = 5     # stage A needs at least this many comparable declarations
DELTA = 0.05      # log-space floor on the scale estimate
MAD_CONST = 1.4826

# Secrecy jurisdictions for stage C. Edit this list to match your own
# risk policy; it is deliberately a plain, auditable constant.
SECRECY_JURISDICTIONS = {
    "HKG", "SGP", "ARE", "PAN", "CYP", "MLT", "LUX", "VGB", "BHS",
    "SYC", "MUS", "LBR", "KNA", "BRB", "MAC", "LIE", "AND", "MCO",
}

REQUIRED_COLUMNS = [
    "HS6 Code",
    "Flow",
    "Net Mass",
    "Item Price",
    "Partner Country",
    "Country of Consignment",
]

TIER_LABEL = {
    0: "0 - no evidence",
    1: "1 - uncorroborated",
    2: "2 - corroborated",
}


class PipelineError(ValueError):
    """Raised when the uploaded file cannot be processed."""


# ---------------------------------------------------------------- loading


def read_declarations(path_or_buffer) -> pd.DataFrame:
    """Read a declaration file, tolerating the encodings customs exports use."""
    last_error: Exception | None = None
    for encoding in ("utf-8", "utf-8-sig", "latin-1"):
        try:
            if hasattr(path_or_buffer, "seek"):
                path_or_buffer.seek(0)
            return pd.read_csv(path_or_buffer, encoding=encoding, low_memory=False)
        except UnicodeDecodeError as exc:
            last_error = exc
    raise PipelineError(f"Could not decode the file: {last_error}")


def validate(df: pd.DataFrame) -> None:
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise PipelineError(
            "The file is missing required columns: " + ", ".join(missing)
        )
    if len(df) == 0:
        raise PipelineError("The file contains no rows.")


# ---------------------------------------------------------------- stages


def _robust_z(values: pd.Series, keys: list[pd.Series], min_peers: int) -> pd.Series:
    """Two-sided robust deviation of log(values) within the group defined by keys."""
    logged = np.log(values)
    grouped = logged.groupby(keys)
    median = grouped.transform("median")
    mad = grouped.transform(lambda x: (x - x.median()).abs().median())
    # count, not size: a declaration with no usable unit value is not a peer
    support = grouped.transform("count")
    scale = np.maximum(MAD_CONST * mad, DELTA)
    score = ((logged - median) / scale).abs()
    return score.where(support >= min_peers), support


def stage_a_unit_value(df: pd.DataFrame) -> pd.DataFrame:
    """A: is the price per kilogram odd against peers in the same product line?"""
    usable = df["Net Mass"].gt(0) & df["Item Price"].gt(0)
    upk = (df["Item Price"] / df["Net Mass"]).where(usable)
    score, support = _robust_z(upk.where(upk.gt(0)), [df["hs6"], df["Flow"]], MIN_PEERS)
    return pd.DataFrame({"unit_value_per_kg": upk, "A_score": score, "A_peers": support})


def stage_b_gravity(df: pd.DataFrame) -> pd.Series:
    """B: is the consignment larger than the corridor's economic mass predicts?"""
    value = df["Item Price"]
    partner_mass = df.groupby("Partner Country")[value.name].sum()
    product_mass = df.groupby("hs2")[value.name].sum()

    corridor = (
        df.groupby(["Partner Country", "hs2"])
        .agg(corridor_value=(value.name, "sum"), corridor_n=(value.name, "size"))
        .reset_index()
    )
    corridor = corridor[corridor.corridor_value > 0]
    if len(corridor) < 3:
        raise PipelineError(
            "Too few partner-by-product corridors to fit the gravity equation."
        )

    corridor["ln_partner_mass"] = np.log(corridor["Partner Country"].map(partner_mass))
    corridor["ln_product_mass"] = np.log(corridor["hs2"].map(product_mass))
    design = corridor[["ln_partner_mass", "ln_product_mass"]]

    model = LinearRegression().fit(design, np.log(corridor.corridor_value))
    corridor["expected_per_declaration"] = (
        np.exp(model.predict(design)) / corridor.corridor_n
    )

    merged = df.merge(
        corridor[["Partner Country", "hs2", "expected_per_declaration"]],
        on=["Partner Country", "hs2"],
        how="left",
    )
    expected = merged["expected_per_declaration"].to_numpy()
    with np.errstate(divide="ignore", invalid="ignore"):
        score = np.log(value.to_numpy() / expected)
    return pd.Series(score, index=df.index).replace([np.inf, -np.inf], np.nan)


def stage_c_routing(df: pd.DataFrame, secrecy: set[str] | None = None) -> pd.Series:
    """C: does the goods path or the counterparty sit in a secrecy jurisdiction?"""
    secrecy = SECRECY_JURISDICTIONS if secrecy is None else secrecy
    partner = df["Partner Country"].astype(str).str.strip().str.upper()
    consignment = df["Country of Consignment"].astype(str).str.strip().str.upper()
    return (
        partner.isin(secrecy).astype(int)
        + consignment.isin(secrecy).astype(int)
        + partner.ne(consignment).astype(int)
    )


# ---------------------------------------------------------------- the process


def run(df: pd.DataFrame, secrecy: set[str] | None = None) -> pd.DataFrame:
    """Append the four stages, the tier and the priority to a declaration table."""
    validate(df)
    out = df.copy()

    out["hs6"] = out["HS6 Code"].astype(str).str.replace(r"\.0$", "", regex=True).str.zfill(6)
    out["hs2"] = out["hs6"].str[:2]

    a = stage_a_unit_value(out)
    out["unit_value_per_kg"] = a["unit_value_per_kg"]
    out["A_score"] = a["A_score"]
    out["A_peers"] = a["A_peers"].fillna(0).astype(int)
    out["B_score"] = stage_b_gravity(out)
    out["C_score"] = stage_c_routing(out, secrecy)
    out["M_materiality"] = out["Item Price"].rank(pct=True)

    # percentile ranks, so the three pathways are commensurable
    out["A_pct"] = out["A_score"].rank(pct=True)
    out["B_pct"] = out["B_score"].rank(pct=True)
    out["C_pct"] = out["C_score"] / 3.0

    out["A_fired"] = out["A_pct"].gt(FIRE_PCT).fillna(False).astype(bool)
    out["B_fired"] = out["B_pct"].gt(FIRE_PCT).fillna(False).astype(bool)
    out["C_fired"] = out["C_score"].ge(1)

    out["pathways_assessable"] = (
        out["A_score"].notna().astype(int) + out["B_score"].notna().astype(int) + 1
    )
    out["pathways_fired"] = (
        out["A_fired"].astype(int) + out["B_fired"].astype(int) + out["C_fired"].astype(int)
    )
    out["fired_labels"] = [
        " · ".join(n for n, f in zip("ABC", flags) if f) or "—"
        for flags in zip(out["A_fired"], out["B_fired"], out["C_fired"])
    ]

    out["tier"] = out["pathways_fired"].clip(upper=2)
    out["tier_label"] = out["tier"].map(TIER_LABEL)

    # anomaly averages only the pathways that could actually be assessed
    out["anomaly"] = (
        out["A_pct"].fillna(0) + out["B_pct"].fillna(0) + out["C_pct"]
    ) / out["pathways_assessable"]
    out["priority"] = out["anomaly"] * out["M_materiality"]

    # lexicographic: tier first, priority second
    out = out.sort_values(
        ["tier", "priority"], ascending=[False, False], kind="mergesort"
    ).reset_index(drop=True)
    out.insert(0, "rank", np.arange(1, len(out) + 1))
    return out


def summarise(scored: pd.DataFrame) -> dict:
    """Counts the interface shows the analyst."""
    counts = scored["tier"].value_counts().reindex([0, 1, 2]).fillna(0).astype(int)
    return {
        "total": int(len(scored)),
        "tier2": int(counts[2]),
        "tier1": int(counts[1]),
        "tier0": int(counts[0]),
        "not_fully_assessable": int((scored["pathways_assessable"] < 3).sum()),
    }


OUTPUT_COLUMNS_FIRST = [
    "rank", "tier_label", "fired_labels", "pathways_fired", "pathways_assessable",
    "anomaly", "M_materiality", "priority",
    "A_score", "B_score", "C_score", "A_peers", "unit_value_per_kg",
]


def tier_table(scored: pd.DataFrame, tier: int) -> pd.DataFrame:
    """One tier's declarations, signal columns first, then every original column."""
    subset = scored[scored["tier"] == tier].copy()
    original = [c for c in subset.columns if c not in OUTPUT_COLUMNS_FIRST + [
        "hs6", "hs2", "A_pct", "B_pct", "C_pct", "A_fired", "B_fired", "C_fired", "tier"]]
    ordered = [c for c in OUTPUT_COLUMNS_FIRST if c in subset.columns] + original
    return subset[ordered].round(
        {"anomaly": 4, "M_materiality": 4, "priority": 4,
         "A_score": 3, "B_score": 3, "unit_value_per_kg": 4}
    )
