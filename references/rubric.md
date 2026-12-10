# Quality rubric
Standalone mode only. When AKOS is present, score with the AKOS Review Summary (core/scoring-model.md); the two scores are not comparable.

Rate each dimension 0 (blocked), 1 (poor), 2 (mixed), 3 (good), 4 (excellent), or N/T (not tested). No score without evidence.
| Dimension | Weight |
|---|---:|
| Task usability | 25 |
| Accessibility | 20 |
| Hierarchy and typography | 15 |
| Consistency and tokens | 15 |
| Responsive behavior | 10 |
| States and recovery | 10 |
| Motion and polish | 5 |
Weighted score = sum(weight × rating/4) over tested dimensions divided by tested weight × 100. Report tested weight separately; do not compare scores with different coverage. P0/P1 blockers override numeric scores. No release recommendation with unresolved critical evidence gaps.
