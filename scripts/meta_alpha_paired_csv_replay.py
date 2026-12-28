"""Replay the two equal-weight factor scores from a frozen paired input CSV."""
import argparse
import csv
import json
from collections import defaultdict
from itertools import groupby


def percentiles(rows, field):
    ordered = sorted(rows, key=lambda row: float(row[field]))
    result = {}
    offset = 0
    for _, group in groupby(ordered, key=lambda row: float(row[field])):
        tied = list(group)
        rank = (offset + (len(tied) - 1) / 2) / (len(ordered) - 1) if len(ordered) > 1 else 0.5
        for row in tied:
            result[row["market"], row["code"]] = rank
        offset += len(tied)
    return result


def replay(rows):
    accepted = [row for row in rows if row["status"] == "ok"]
    groups = defaultdict(list)
    for row in accepted:
        groups[row["market"], row["industry"]].append(row)
    momentum = percentiles(accepted, "vendor_adjusted_momentum")
    two = {}
    three = {}
    for group in groups.values():
        value = percentiles(group, "earnings_yield")
        quality = percentiles(group, "gross_profit_assets")
        for key in value:
            two[key] = (value[key] + quality[key]) / 2
            three[key] = (value[key] + quality[key] + momentum[key]) / 3
    if len(two) != len(accepted):
        raise ValueError("Duplicate market and issuer in matched universe")
    return [[code for market, code in sorted(scores, key=lambda key: (-scores[key], key))[:20]]
            for scores in (two, three)]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv_path")
    args = parser.parse_args()
    with open(args.csv_path, encoding="utf-8", newline="") as source:
        print(json.dumps(replay(list(csv.DictReader(source)))))
