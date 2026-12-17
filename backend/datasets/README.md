# Dataset provenance

| File | Source | Usage |
|---|---|---|
| `occupations.csv` | 19 illustrative job profiles authored for HirePoint. The reference column links to [PSA PSOC](https://psa.gov.ph/classification/psoc), [TESDA](https://www.tesda.gov.ph/), and O\*NET OnLine occupation summaries. | Defines careers, sample skills and prototype criteria for the simulation. |
| `labeled_matches.csv` | 4,750 synthetic rows generated locally by `training/train_model.py`, 250 per profile. The simulator creates six numerical features and one rubric label per pair. | Fits and evaluates the supervised Random Forest. No real resumes, applicants, recruiter labels, or hiring outcomes are included. |
| `tests/fixtures/` | Fictional, manually authored example resumes created for this capstone. | Exercises the PDF and screening flow. Excluded from model training and the reported synthetic metrics. |
| `external_matches.csv` | Michael Ozon, [Candidate-Job Matching Synthetic Dataset](https://huggingface.co/datasets/michaelozon/candidate-matching-synthetic), MIT metadata, revision `178ab864dcad9910c5670d43e4bdbbb901a11f18`. | Six-feature rows, source IDs, split, and label origins. Used directly in fitting and in a separate holdout. |

## External training source

The publisher describes its profiles as synthetic and generated with Qwen 2.5. The publisher's listed relevant matches use skill and role/seniority rules. The shipped HirePoint application predicts with a local Random Forest. The training script reads numeric CSV features and calls no generative service. If your course also excludes externally generated examples, source independently rated permissioned pairs before claiming that requirement is met.

The supplied parquet lists relevant candidate IDs per job. The importer maps publisher-listed positives to class 100. It samples separate comparison pairs with no shared normalized required skills and a different role, maps them to class 25, and records them as `sampled_disjoint_control`. These class-25 labels are project-created controls. Unlisted candidates in general have no source label. Classes 50 and 75 come from the original simulator. The published source includes required skills but no explicit required degree or years columns used by this adapter, so it uses the app's Any education and zero minimum experience settings, with no field-specific or role-history requirement. The external experiment therefore primarily evaluates skills compatibility.

Jobs are grouped by role and normalized skill set. Candidate assignment groups equal selected qualifications together, and train/test membership is disjoint for job and candidate IDs and those group keys. The training script validates disjointness and compares the synthetic-only model, mixed model, hybrid, and recruiter-weighted baseline on the same external holdout. External controls are deliberately easy comparisons. A model can distinguish them perfectly and still fail on ambiguous real résumés. On this holdout, mean Precision@5 was 0.963 for all four comparisons, so the test did not show a shortlist-ranking improvement over the weighted baseline.

## Rebuilding the external feature CSV

The release already includes the prepared CSV and trained model. For reproducibility, use the three original parquet files under [the pinned dataset revision](https://huggingface.co/datasets/michaelozon/candidate-matching-synthetic/tree/178ab864dcad9910c5670d43e4bdbbb901a11f18). Use the files under `jobs/`, `resumes/`, and `matches/`. Install PyArrow for the importer only. The web application does not require it.

```powershell
.\.venv\Scripts\python.exe -m pip install pyarrow
.\.venv\Scripts\python.exe training/import_external.py --jobs jobs.parquet --resumes resumes.parquet --matches matches.parquet
.\.venv\Scripts\python.exe training/train_model.py
```

| Publisher file | SHA-256 |
|---|---|
| jobs parquet | `c13d7c7e0ab510e81117974027de1364f973a27b3cacc8fabfbd8851c352c871` |
| resumes parquet | `4a25add9c3a620c4c396e867063e390fc8084f9b53ed8135def049303a29d7a4` |
| matches parquet | `dab24e40948b2da348c6df7072b5b5fe3bb6ef8cab335f88eef5d5667ee79a92` |

See [EXTERNAL_LICENSE.txt](EXTERNAL_LICENSE.txt) for attribution and MIT terms. The prepared CSV contains synthetic source IDs and numerical features.

## Role references

- [O\*NET OnLine: Registered Nurses](https://www.onetonline.org/link/summary/29-1141.00)
- [O\*NET OnLine: Family Medicine Physicians](https://www.onetonline.org/link/summary/29-1215.00)
- [O\*NET OnLine: Lawyers](https://www.onetonline.org/link/summary/23-1011.00)
- [O\*NET OnLine: Bookkeeping, Accounting, and Auditing Clerks](https://www.onetonline.org/link/summary/43-3031.00)
- [O\*NET OnLine: Film and Video Editors](https://www.onetonline.org/link/summary/27-4032.00)
- [O\*NET OnLine: Tutors](https://www.onetonline.org/link/summary/25-3041.00)

The occupational sites are references. The CSV rows are simulated and the job requirements are example recruiter settings. For independent comparison, have reviewers label fictional or consented resume-to-job pairs, keep applicants out of both training and test where they overlap, and compare the weighted rule baseline and hybrid on the same untouched test cases. The supplied synthetic evaluation measures the model's ability to reproduce generated labels. Confirm the dataset format with the instructor if a public dataset is required.

## Work-duty evidence and ranking checks (V7)

`work_evidence.json` contains hand-authored task-to-skill rules informed by the O*NET occupation pages linked inside the file. It is a deterministic evidence dictionary, with initial coverage for web development, payroll and reconciliation. It never attributes a named technology such as React from a job title or a generic duty. O*NET describes occupational work. It does not prescribe HirePoint's points, recency adjustment, seniority adjustment, or recommendation thresholds. Those are project rules.

The existing Random Forest still uses the six existing feature positions and the supplied feature datasets. The hybrid baseline incorporates the new evidence weighting and recency rules. This release uses the bundled fitted model and requires no retraining. The earlier model evaluation describes the training artifact and dataset holdouts. It is separate from the V7 end-to-end tests of PDF inputs and ranking.

The fictional PDFs under `tests/fixtures/v7/` are separate from model training. Run `python tests/test_work_evidence.py` with English Tesseract installed. It checks ranking differences for work versus school projects, stronger duty evidence, seniority, occupation relevance, and recency. It also checks genuine image-only PDFs, two-column layouts, and a deliberately unreadable scan. The top-five test uses author-labelled sample cases for regression. Its result measures that fixture only. Independent reviewer testing is still needed for claims about general hiring accuracy.
