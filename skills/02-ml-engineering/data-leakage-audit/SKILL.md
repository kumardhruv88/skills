---
name: data-leakage-audit
description: Audit an ML dataset and pipeline for data leakage before trusting a score - target leakage (features recorded after the outcome, label proxies, columns identical to the target) and train/test contamination (exact and near-duplicate rows across splits, the same customer/patient/device in both splits, test rows earlier than training data, preprocessing or feature engineering fitted on the full dataset). Includes a standard-library script that compares train.csv and test.csv and reports duplicates, group overlap, time overlap, near-perfect single-feature predictors (rank AUC / category purity) and suspicious column names, exiting 1 on high-severity findings. Use when a model scores suspiciously well, when offline accuracy collapses in production, before publishing or shipping a model, when reviewing a train/test split or a Kaggle-style notebook, or when asked "is there leakage in this data?".
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/leakage_audit.py and scripts/make_examples.py. Fixes are described with scikit-learn (Pipeline, ColumnTransformer, GroupKFold, TimeSeriesSplit) but apply to any library.
metadata:
  domain: 02-ml-engineering
  type: review
  tier: bronze
  hardware: cpu
  tags: data-leakage,ml-engineering,train-test-split,cross-validation,scikit-learn,reproducibility,review
  verified: "2026-12-19"
  version: "0.1.0"
---

# Data Leakage Audit

Leakage is information in training or evaluation that will not exist when the model is used. It makes a
model look excellent offline and fail in production. It is not caught by reading the model code: you have
to check the data, the split and the order of the pipeline.

## When to use
- A model scores suspiciously well (AUC 0.99 on a hard problem, beats every published baseline).
- Offline metrics are much better than production or a later holdout.
- Before shipping or publishing a model, and when reviewing someone else's split or notebook.

## When not to use
- The model is simply bad on both offline and production data: that is model or feature quality, not leakage.
- Data drift after deployment with an honest split: monitor drift and retrain instead.
- Membership-inference or training-data extraction (privacy leakage from a trained model): that is a
  security review, not a split audit.

## Inputs to gather first
1. **The prediction moment:** when is the prediction made, and what is known at that moment? Every feature
   must be available then.
2. **The unit and the entities:** row = what? Which columns identify customers, patients, devices, sessions?
3. **Time:** the event timestamp of each row, and how production will receive data (future only).
4. **The pipeline code:** where splitting, scaling, imputation, encoding, feature selection and resampling
   happen relative to each other.

## Procedure
Work through the checklist; record pass/fail with evidence for each item.

1. **Run the audit script** on the split exactly as used for evaluation:
   ```bash
   python scripts/leakage_audit.py train.csv test.csv --target churned --id row_id \
       --group customer_id --time snapshot_date
   python scripts/leakage_audit.py assets/leaky_train.csv assets/leaky_test.csv --target churned \
       --id row_id --group customer_id --time snapshot_date        # 5 high findings, exit 1
   python scripts/leakage_audit.py assets/clean_train.csv assets/clean_test.csv --target churned \
       --id row_id --group customer_id --time snapshot_date        # no findings, exit 0
   ```
   On the leaky example it reports 12 duplicated rows (10.7% of test), 12 customers in both splits, test
   rows earlier than training data, `churn_flag` as a recoding of the target, `cancel_reason` with AUC 1.0,
   and `refund_amount` at AUC 0.90. On the clean, time-split pair the strongest single feature
   (`tenure_months`) reaches AUC 0.71.
   Regenerate the examples with `python scripts/make_examples.py`.
2. **Target leakage - every feature known at prediction time?** For each high/medium single-feature finding
   and each name hint, find when the value is written (cancellation reason, refund, discharge code,
   "resolved_at"). If after the prediction moment: drop it or rebuild it as of the prediction time
   (point-in-time joins). A strong feature is not automatically leakage; one that is near-perfect usually is.
3. **Contamination - are splits independent?**
   - Exact and near-duplicates: deduplicate *before* splitting (and dedupe augmented copies of one source).
   - Entities: split by group (`GroupKFold`, `StratifiedGroupKFold`, `GroupShuffleSplit`) so a customer,
     patient or device is only in one split.
   - Time: when production predicts the future, train on the past and test on later data (a cutoff date,
     `TimeSeriesSplit`, with a gap if labels mature later). Random K-fold on temporal data leaks.
4. **Pipeline order - is anything fitted on the full data?** Scaling, imputation, target/mean encoding,
   feature selection, PCA, vocabulary building and oversampling (SMOTE) must be fitted inside the training
   fold. Put them in an sklearn `Pipeline` / `ColumnTransformer` and pass the whole pipeline to
   `cross_val_score` or `GridSearchCV`; resample only training folds (imbalanced-learn's `Pipeline`).
5. **Features built from aggregates:** rolling means, customer lifetime totals and "days until" features
   must use only rows before the prediction time; check the window end, not just the column name.
6. **Hyperparameter selection:** tuning on the test set is leakage too. Use nested CV or a separate
   validation split and touch the test set once.
7. **Re-score after fixes** and compare: a large drop confirms the leak. Report both numbers.

## Verification
- `leakage_audit.py` exits 0 on the final split (or each remaining high finding is explained in writing).
- Every feature has a documented "available at prediction time" source.
- All fitted preprocessing lives inside the cross-validated pipeline (no `fit` on the full `X` before
  splitting).
- A time-based or group-based holdout gives a score close to cross-validation; production or a later
  holdout confirms it.

## Common mistakes
- `StandardScaler().fit(X)` or `SelectKBest().fit(X, y)` before `train_test_split`.
- Random splits on time series, or on data with many rows per customer/patient.
- Duplicates (or augmented copies of one image) in both train and test.
- Features written after the outcome: cancellation reason, refund, final diagnosis, closing status.
- Target encoding computed on the full dataset.
- Oversampling before splitting, so synthetic copies of test rows sit in training.
- Re-using the test set for model selection until it stops being a test set.

## Security notes
- Training data often holds personal data: run the audit locally, do not paste rows into external tools, and
  keep the JSON report out of public repositories (it may contain example group values).
- The script only reads the two CSVs (1,000,000 rows and 2,000 columns per file at most) and makes no
  network calls. Spreadsheet tools may evaluate cells beginning with `=`, `+`, `-` or `@` when you open
  CSVs; inspect untrusted data with a text editor or the script.

## References
- Kaufman, S., Rosset, S., Perlich, C. & Stitelman, O. (2012), *Leakage in data mining: Formulation,
  detection, and avoidance*, ACM Transactions on Knowledge Discovery from Data 6(4), Article 15.
  https://doi.org/10.1145/2382577.2382579
- Kapoor, S. & Narayanan, A. (2023), *Leakage and the reproducibility crisis in machine-learning-based
  science*, Patterns 4(9), 100804. https://doi.org/10.1016/j.patter.2023.100804
- scikit-learn, *Common pitfalls and recommended practices* (data leakage):
  https://scikit-learn.org/stable/common_pitfalls.html
- scikit-learn, *Cross-validation* (group and time-series iterators):
  https://scikit-learn.org/stable/modules/cross_validation.html
