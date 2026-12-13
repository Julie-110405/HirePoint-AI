"""Prepare source-labelled positives and explicitly sampled controls from published parquet."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import random

import pyarrow.parquet as parquet
from train_model import ROOT, FEATURES
from scoring import norm_skill, score_applicant


SOURCE = "michaelozon/candidate-matching-synthetic"
REVISION = "178ab864dcad9910c5670d43e4bdbbb901a11f18"
COLUMNS = ["source", "source_revision", "split", "role_group", "job_id", "job_group",
           "candidate_id", "candidate_group", "label_origin", "label", *FEATURES]


def stable_key(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def prepare(jobs, resumes, matches):
    rng = random.Random(42)
    labels = {row["job_id"]: set(row["relevant_resume_ids"]) for row in matches}
    roles = sorted({row["job_title"].strip().lower() for row in jobs})
    test_roles = set(rng.sample(roles, max(1, round(len(roles) * .25))))
    candidates = {"train": {}, "test": {}}
    for row in sorted(resumes, key=lambda item: item["resume_id"]):
        skills = {norm_skill(skill) for skill in row["skills"]}
        group = stable_key([row["role"].lower(), sorted(skills), row["education"], row["years_experience"]])
        split = "test" if int(group[:8], 16) % 4 == 0 else "train"
        candidates[split][row["resume_id"]] = (row, skills, group)

    limits = {"train": 330, "test": 100}
    counts = dict.fromkeys(limits, 0)
    jobs = sorted(jobs, key=lambda row: row["job_id"])
    rng.shuffle(jobs)
    seen_jobs = set()
    for row in jobs:
        role = row["job_title"].strip().lower()
        split = "test" if role in test_roles else "train"
        requirements = {norm_skill(skill) for skill in row["must_have_skills"]}
        key = stable_key([role, sorted(requirements)])
        relevant = labels.get(row["job_id"], set())
        if counts[split] >= limits[split] or not requirements or not relevant or key in seen_jobs:
            continue
        pool = candidates[split]
        positive_ids = sorted(relevant.intersection(pool))
        rng.shuffle(positive_ids)
        positives, groups = [], set()
        for candidate_id in positive_ids:
            group = pool[candidate_id][2]
            if group in groups:
                continue
            positives.append(candidate_id)
            groups.add(group)
            if len(positives) == 6:
                break
        if not positives:
            continue
        controls = []
        choice = sorted(pool)
        rng.shuffle(choice)
        for candidate_id in choice:
            profile, skills, group = pool[candidate_id]
            if (candidate_id in relevant or group in groups or requirements & skills
                    or profile["role"].strip().lower() == role):
                continue
            controls.append(candidate_id)
            groups.add(group)
            if len(controls) == len(positives):
                break
        count = min(len(positives), len(controls))
        if not count:
            continue
        seen_jobs.add(key)
        counts[split] += 1
        job = {"required_skills": row["must_have_skills"], "min_education": "Any",
               "min_experience_years": 0, "weight_skills": 50, "weight_education": 20,
               "weight_experience": 30}
        for chosen, origin, label in [(positives, "published_relevant", 100),
                                      (controls, "sampled_disjoint_control", 25)]:
            for candidate_id in chosen[:count]:
                profile, _, candidate_group = pool[candidate_id]
                candidate = {"skills": profile["skills"], "education": [{"degree": profile["education"]}],
                             "total_experience_years": profile["years_experience"]}
                features = score_applicant(job, candidate, include_model=False)["features"]
                yield [SOURCE, REVISION, split, role, row["job_id"], key, candidate_id,
                       candidate_group, origin, label, *[round(value, 8) for value in features]]


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--jobs", type=Path, required=True)
    cli.add_argument("--resumes", type=Path, required=True)
    cli.add_argument("--matches", type=Path, required=True)
    options = cli.parse_args()
    rows = list(prepare(*(parquet.read_table(path).to_pylist()
                          for path in (options.jobs, options.resumes, options.matches))))
    with (ROOT / "datasets" / "external_matches.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(COLUMNS)
        writer.writerows(rows)
    print(f"Prepared {len(rows):,} external-derived pairs.")
