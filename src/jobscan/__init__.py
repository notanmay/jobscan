"""jobscan — scan job boards, score matches against your resume, track in a CSV.

The Python package does the deterministic work (sourcing, dedupe, the stateful
CSV tracker, a cheap pre-score). The relevance scoring itself is done by Claude
Code via the bundled plugin/skill, not by this package.
"""

__version__ = "0.1.3"
