"""Train the compatibility forest and evaluate it on separate data sources."""
import csv
import json
import random
from collections import Counter, defaultdict
import sys
from pathlib import Path

import joblib
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import classification_report, mean_absolute_error
from sklearn.model_selection import GroupShuffleSplit

ROOT = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(ROOT))
from ml_service import FEATURES, MODEL, similarity
from scoring import score_skills


def label_for(value):
    return 100 if value >= 80 else 75 if value >= 65 else 50 if value >= 50 else 25


def generate_rows(jobs):
    rng = random.Random(42)
    for job in jobs:
        skills = job["skills"].split("|")
        for number in range(250):
            have = rng.sample(skills, rng.randrange(len(skills) + 1))
            other = rng.choice([role for role in jobs if role != job])
            have += rng.sample(other["skills"].split("|"), 2)
            s = score_skills(skills, have)[0]
            base_education = 100 if job["education"] == "Any" else rng.choice([0, 33.33, 66.67, 100, 100])
            base_experience = rng.choice([0, 50, 100, 100]) if int(job["years"]) else 100
            field = rng.choice([0, base_education, base_education]) if job["accepted_field"] else base_education
            relevant = rng.choice([0, 50, 100, 100]) if job["relevant_role"] else base_experience
            e = rng.choice([field, base_education]) if job["accepted_field"] else base_education
            x = rng.choice([relevant, base_experience]) if job["relevant_role"] else base_experience
            sim = similarity(skills, have)
            # This rubric creates demonstration labels. It supplies the target, not recruiter judgments.
            label = label_for(.48 * s + .12 * e + .12 * x + .04 * sim + .12 * field + .12 * relevant)
            yield [job["industry"], job["title"], f'{job["industry"]}-{number:03}', "|".join(have),
                   s, e, x, sim, field, relevant, label, "synthetic_rubric_v2"]


def main():
    with (ROOT / "datasets" / "occupations.csv").open(encoding="utf-8") as source:
        jobs = list(csv.DictReader(source))
    rows = list(generate_rows(jobs))
    with (ROOT / "datasets" / "labeled_matches.csv").open("w", encoding="utf-8", newline="") as target:
        writer = csv.writer(target)
        writer.writerow(["industry", "job_title", "applicant_id", "skills", *FEATURES, "label", "provenance"])
        writer.writerows(rows)
    x, y = [row[4:10] for row in rows], [row[10] for row in rows]
    train, test = next(GroupShuffleSplit(n_splits=1, test_size=.25, random_state=42).split(
        x, y, groups=[row[0] for row in rows]))
    with (ROOT / "datasets" / "external_matches.csv").open(encoding="utf-8", newline="") as source:
        external = list(csv.DictReader(source))
    external_train = [row for row in external if row["split"] == "train"]
    external_test = [row for row in external if row["split"] == "test"]
    if not external_train or not external_test:
        raise ValueError("External training and test sets must both be present.")
    for key in ("role_group", "job_id", "job_group", "candidate_id", "candidate_group"):
        if {row[key] for row in external_train} & {row[key] for row in external_test}:
            raise ValueError(f"External training and test share {key}.")

    def extract(group):
        return [[float(row[feature]) for feature in FEATURES] for row in group], [int(row["label"]) for row in group]

    def fit(features, labels):
        return RandomForestClassifier(n_estimators=100, max_depth=12, random_state=42,
                                      class_weight="balanced", n_jobs=1).fit(features, labels)

    original_x, original_y = [x[i] for i in train], [y[i] for i in train]
    ext_x, ext_y = extract(external_train)
    original = fit(original_x, original_y)
    forest = fit(original_x + ext_x, original_y + ext_y)
    forest.hirepoint_features_ = FEATURES
    forest.hirepoint_model_version_ = MODEL

    def scores(model, data):
        return model.predict_proba(data) @ model.classes_

    def baseline(features):
        return [.50 * row[0] + .20 * row[1] + .30 * row[2] for row in features]

    test_x, test_y = extract(external_test)
    weighted = baseline(test_x)
    original_scores, mixed_scores = scores(original, test_x), scores(forest, test_x)
    hybrid = [(a + b) / 2 for a, b in zip(weighted, mixed_scores)]
    indexes = defaultdict(list)
    for index, row in enumerate(external_test):
        indexes[row["job_id"]].append(index)

    def metrics(values):
        predicted = [100 if value >= 62.5 else 25 for value in values]
        precision = []
        for group in indexes.values():
            top = sorted(group, key=lambda i: (-values[i], external_test[i]["candidate_id"]))[:5]
            precision.append(sum(test_y[i] == 100 for i in top) / len(top))
        return {"mean_absolute_error": round(mean_absolute_error(test_y, values), 4),
                "match_vs_control": classification_report(test_y, predicted, labels=[25, 100],
                                                          zero_division=0, output_dict=True),
                "mean_precision_at_5": round(sum(precision) / len(precision), 4)}

    synthetic_x, synthetic_y = [x[i] for i in test], [y[i] for i in test]
    evaluation = {
        "model": MODEL,
        "warning": "External source examples are third-party synthetic. Published positives and constructed disjoint controls do not validate real hiring outcomes.",
        "training_rows": len(original_x) + len(ext_x),
        "test_rows": len(synthetic_x) + len(test_x),
        "synthetic_training_rows": len(original_x),
        "synthetic_test_rows": len(synthetic_x),
        "external_training_rows": len(ext_x),
        "external_test_rows": len(test_x),
        "external_job_counts": {split: len({row["job_id"] for row in group})
                                for split, group in (("train", external_train), ("test", external_test))},
        "external_test_role_groups": sorted({row["role_group"] for row in external_test}),
        "external_train_by_label_origin": dict(Counter(row["label_origin"] for row in external_train)),
        "external_test_by_label_origin": dict(Counter(row["label_origin"] for row in external_test)),
        "external_source": external[0]["source"],
        "external_revision": external[0]["source_revision"],
        "synthetic_held_out_industries": sorted({rows[i][0] for i in test}),
        "synthetic_test_mae": {name: round(mean_absolute_error(synthetic_y, values), 4)
                               for name, values in (("weighted_baseline", baseline(synthetic_x)),
                                                    ("synthetic_only", scores(original, synthetic_x)),
                                                    ("mixed_model", scores(forest, synthetic_x)))},
        "external_holdout": {name: metrics(values) for name, values in
                             (("weighted_baseline", weighted), ("synthetic_only_model", original_scores),
                              ("mixed_model", mixed_scores), ("hybrid_50_50", hybrid))},
    }
    (ROOT / "models" / "evaluation.json").write_text(json.dumps(evaluation, indent=2) + "\n", encoding="utf-8")
    joblib.dump(forest, ROOT / "models" / "match_model.joblib", compress=3)
    print(f"Training: {len(original_x):,} internal synthetic + {len(ext_x):,} external-derived rows.")
    print(f"Holdout: {len(synthetic_x):,} internal synthetic + {len(test_x):,} external-derived rows.")


if __name__ == "__main__":
    main()
