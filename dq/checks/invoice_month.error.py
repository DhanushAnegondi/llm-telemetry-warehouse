import csv
import os
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from dqkit import Skip

TOLERANCE = Decimal("0.02")
MONTH = (date(2024, 2, 1), date(2024, 3, 1))


def off(pipeline, invoice):
    if invoice == 0:
        return pipeline != 0
    return abs(pipeline - invoice) > TOLERANCE * invoice


def check(conn):
    root = os.environ.get("LTW_DATA")
    path = Path(root or ".") / "invoice/openai-2024-02.csv"
    if not root or not path.is_file():
        raise Skip(f"invoice file openai-2024-02.csv not found under LTW_DATA={root}")
    pipeline = dict(
        conn.execute(
            "select model, sum(cost_usd) from mart.cost_daily"
            " where source = 'traffic' and day >= %s and day < %s group by model",
            MONTH,
        ).fetchall()
    )
    if not pipeline:
        raise Skip("no mart.cost_daily rows for source traffic in 2024-02")
    out, invoiced = [], {}
    with path.open(newline="") as handle:
        for row in csv.DictReader(handle):
            try:
                invoiced[row["model"]] = Decimal(row["cost_usd"])
            except InvalidOperation:
                out.append({"rule_id": "invoice_cost_missing", "model": row["model"]})
    for model, cost in sorted(invoiced.items()):
        if model not in pipeline:
            out.append(
                {"rule_id": "model_missing_in_pipeline", "model": model, "invoice": str(cost)}
            )
        elif off(pipeline[model], cost):
            out.append(
                {
                    "rule_id": "model_off_over_2pct",
                    "model": model,
                    "invoice": str(cost),
                    "pipeline": str(pipeline[model]),
                }
            )
    out += [
        {"rule_id": "model_missing_in_invoice", "model": m, "pipeline": str(pipeline[m])}
        for m in sorted(pipeline.keys() - invoiced.keys())
    ]
    total_invoice, total_pipeline = sum(invoiced.values(), Decimal(0)), sum(pipeline.values())
    if off(total_pipeline, total_invoice):
        out.append(
            {
                "rule_id": "month_total_off_over_2pct",
                "invoice": str(total_invoice),
                "pipeline": str(total_pipeline),
            }
        )
    return out
