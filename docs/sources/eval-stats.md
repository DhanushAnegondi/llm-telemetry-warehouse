# Source cards: Cohen's kappa, bootstrap CI, MinHash/LSH, LLM-judge bias (M0.2b)
Fetched 2026-12-14. Quotes checked against fetched page text or pdftotext output.

### es-1 Cohen's kappa definition
claim: kappa = (p_o - p_e) / (1 - p_e), p_o = observed agreement, p_e = agreement expected by chance from each annotator's label frequencies; range -1 to 1; 0 = no agreement beyond chance; symmetric in the two annotators; optional linear/quadratic weights for ordinal labels.
url: https://scikit-learn.org/stable/modules/generated/sklearn.metrics.cohen_kappa_score.html
version: scikit-learn stable (page shows cohen_kappa_score(y1, y2, *, labels, weights, sample_weight, replace_undefined_by))
fetched: 2026-12-14
quote: "\kappa = (p_o - p_e) / (1 - p_e)" (page renders the formula as \[\kappa = (p_o - p_e) / (1 - p_e)\])
quote2: "0.0 indicates no agreement beyond what would be expected by chance."
quote3: "The kappa statistic is symmetric, so swapping y1 and y2 doesn't change the value."
note: The page cites Cohen 1960 as reference [1] ("A coefficient of agreement for nominal scales", Educational and Psychological Measurement); the 1960 paper itself was not fetched (paywalled).

### es-2 kappa interpretation caveats
UNSUPPORTED: the sklearn page gives no verbal bands (e.g. Landis-Koch) and no prevalence/bias caveat. Pages checked: sklearn cohen_kappa_score reference, sklearn model_evaluation user guide (grep for interpretation/caveat found nothing). Report kappa with the raw agreement, label counts and CI; write any "moderate/substantial" labelling as unverified.

### es-3 bootstrap CI (default BCa)
claim: A bootstrap CI resamples the data with replacement n_resamples times (default 9999), computes the statistic per resample, and takes the interval of the bootstrap distribution holding confidence_level of values; scipy's default method is BCa, and it calls 'percentile' the most intuitive but "rarely used in practice". Use method='percentile' explicitly for a plain percentile CI.
url: https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.bootstrap.html
version: SciPy stable (signature shows n_resamples=9999, confidence_level=0.95, method='BCa')
fetched: 2026-12-14
quote: "take a random sample of the original sample (with replacement) of the same size as the original sample."
quote2: "While the 'percentile' method is the most intuitive, it is rarely used in practice."
quote3: "symmetric about the median and contains confidence_level of the resampled statistic values."
note: scikit-learn has no bootstrap CI helper checked here; scipy only. The quote3 interval is scipy's definition (symmetric about the median), not necessarily the 2.5/97.5 quantiles in every text.

### es-4 MinHash estimates Jaccard
claim: For a random permutation, the probability that two sets have equal minimum hash equals their Jaccard similarity; so the fraction of matching minima over k permutations estimates Jaccard. Broder's "resemblance" is Jaccard. datasketch MinHash.jaccard returns the estimate.
url: https://web.stanford.edu/class/cs246/slides/03-lsh.pdf (slide: "Claim: Pr[h(C1) = h(C2)] = sim(C1, C2)")
version: Stanford CS246 lecture slides (course by the authors of Mining of Massive Datasets), secondary; primary Broder 1997 below
fetched: 2026-12-14
quote: "Claim: Pr[h(C1) = h(C2)] = sim(C1, C2)" (pdftotext shows a pi glyph after each h; slide text otherwise verbatim)
quote2: "datasketch.MinHash lets you estimate the Jaccard" (https://ekzhu.com/datasketch/minhash.html)
primary: Broder, "On the resemblance and containment of documents" (1997), https://www.cs.princeton.edu/courses/archive/spring13/cos598C/broder97resemblance.pdf. Quote: "is an unbiased estimate of the resemblance of A and B." (Theorem 1). The paper's sketches use the s smallest elements and a mod-m sample, not k permutations; the one-minimum-per-permutation form is from the slides and Broder et al. "Min-Wise Independent Permutations" (not fetched): unverified in the primary.

### es-5 banding / LSH probability and threshold
claim: With b bands of r rows, a pair with Jaccard t becomes a candidate with probability 1 - (1 - t^r)^b. datasketch MinHashLSH takes a Jaccard `threshold` and picks (b, r) by minimising weighted false-positive and false-negative integrals of that curve.
url: https://github.com/ekzhu/datasketch/blob/master/datasketch/lsh.py
version: datasketch master
fetched: 2026-12-14
quote: "_probability = lambda s: 1 - (1 - s ** float(r)) ** float(b)"
quote2: "The Jaccard similarity threshold between 0.0 and 1.0. The initialized MinHash LSH will be optimized for the threshold by minimizing the false positive and false negative."
slides: https://web.stanford.edu/class/cs246/slides/03-lsh.pdf: "Prob. that at least 1 band identical" = "1 - (1 - tr)b" (superscripts lost in pdftotext).
unverified: the closed-form approximate threshold (1/b)^(1/r) is not on any fetched page (slides grep found no "1/b"); do not cite it until read from the mmds.org chapter 3.

### es-6 LLM-judge position and verbosity bias
claim: LLM judges favor a response by position (most favor the first position) and favor longer responses; both are documented limits of LLM-as-a-judge; mitigations include swapping order.
url: https://arxiv.org/abs/2306.05685
version: arXiv 2306.05685 (Zheng et al. 2023, NeurIPS Datasets and Benchmarks)
fetched: 2026-12-14
quote: "Position bias is when an LLM exhibits a propensity to favor certain positions over others."
quote2: "Verbosity bias is when an LLM judge favors longer, verbose responses, even if they are not as clear, high-quality, or accurate as shorter alternatives."
quote3: "Most LLM judges favor the first position."
note: The paper tests GPT-4, GPT-3.5, Claude-v1; its numbers do not carry over to newer judge models: unverified for those.
