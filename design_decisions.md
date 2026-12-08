##### Question 1 : Guardrail enforcement strategy. For the disallowed-language guardrail in Part 2, you had three options: strip the offending text and continue, reject and retry, or pass through flagged for review. Which did you implement, and would your answer differ between a Critical-tier case and a Low-tier case? Why or why not?

For the disallowed-language guardrail, I chose pass through flagged for review instead of stripping the offending text or rejecting and retrying.

I added the "needs_review" and "guardrail_flagged" flags, and set "requires_human_review" to True. This helps caseworkers understand why human review is required. The "needs_review" flag alone could be confusing, whereas "guardrail_flagged" clearly indicates that disallowed language was detected.
 
The fake LLM never generates banned terms, so the guardrail fired only in unit tests, not during the evaluation. The Critical override fired in 200 out of 200 gold-Critical runs, according to the audit.

The policy is the same for Critical and Low tiers, but the cost differs. A flagged Critical case was already going to a human reviewer, so the guardrail adds no extra review cost. A flagged Low case now takes reviewer time that it otherwise would not need. One disadvantage of pass-through is that the clinical text still reaches the review screen, so the UI must make human review mandatory for flagged cases.


##### Question 2 : Fallback provider trust. Your fallback responds more reliably (lower failure_rate) but its content is less trustworthy (higher malformed_rate) than the primary. Should a triage result that was ultimately served by the fallback be treated identically downstream — in the audit trail, in whether requires_human_review is required — to one served by the primary? Justify.

Fallback-served results should not be treated identically to primary-served results because we cannot completely trust the fallback provider, even when its response passes schema validation.

A corrective retry may produce the final triage response, but valid JSON only proves that the output follows the expected format, not that its content is correct. Since the fallback provider has a higher malformed rate, its results require additional human review.

I set "requires_human_review" to True for fallback-served results and added the "served_by_fallback" flag so caseworkers can understand why
review is required. The audit trail records "served_by","fallback_used", every raw attempt, and the "fallback_review" reason.

In the evaluation with different seeds and max primary attempts 1, 11.7% of final results came from the fallback provider. Its token cost was approximately $0.0085 instead of $0.0661 at primary rates, saving around 12% of the total spend. The trade-off is that these fallback-served results always require human review, even when the predicted tier is Low. This adds review cost, but provides an extra safety measure

##### Question 3 : Eval metric choice under asymmetric risk. Misclassifying urgency is not symmetric: predicting Critical when gold is Low wastes a caseworker's time; predicting Low when gold is Critical risks real harm. Plain accuracy treats these the same. What did you actually compute to capture that asymmetry, and why?

To capture the difference between under-triage and over-triage, I computed three metrics:
1. Critical false-negative rate: The number of gold-Critical cases predicted below Critical was 0 out of 200 (0%).
2. Under-triage and over-triage rates: Under-triage means predicting any tier below the gold tier, while over-triage means predicting any tier above the gold tier. The results were 20% under-triage and 30% over-triage.
3. Weighted cost: I assigned 3 points for each tier step under-triaged, 1 point for each tier step over-triaged, and an additional 10 points for a missed Critical case. The average weighted cost was 1.20 per case.

These weights are my assumptions. I gave a higher cost to under-triage because missing an urgent case can cause real harm, whereas over-triage mainly uses extra caseworker time and resources.

The confusion matrix also showed why accuracy alone is not enough. Although overall accuracy was 50%, Critical cases were classified perfectly, while CASE-002 (High) was labelled Low in 100% of runs. This is why I would extend the evaluation gate to include High-tier under-triage as well.


##### Question 4 : Regression gate. Suppose your v2 prompt improved overall tier agreement by 4% but doubled the false-negative rate on Critical cases, compared to v1. Write the actual go/no-go call you'd make, and justify it in one paragraph. There's a real tension here — we want to see you sit in it, not resolve it with a slogan.

My go/no-go decision would mainly depend on the Critical false-negative rate rather than overall tier agreement.

A 4-percentage-point improvement across 1,000 runs means approximately 40 more correct tier predictions, which could save caseworker time. However, if v2 doubles the Critical false-negative rate---for example, from 1 to 2 missed cases out of 200---I would make a NO-GO decision for v2 as shipped. Even one additional missed Critical case can create a real safety risk, so saving reviewer time should not come at the cost of missing urgent cases.

However, 1 versus 2 misses in 200 runs is statistically a small difference. Before completely rejecting v2, I would inspect the missed notes, check whether they were still sent for human review, and see whether the result holds across different evaluation seeds. If v2 has useful improvements elsewhere, I would keep those changes, add a code-side Critical floor, and run the evaluation again. I would also extend the regression gate to cover High-tier under-triage, which the current gate does not fully address.

##### Question 5 :  Cost vs. safety trade-off. Your retry-on-invalid-output logic adds cost (extra calls) when the first attempt doesn't validate. At what point — if any — would you stop retrying and fail safe instead, and what does "failing safe" actually return to the caseworker? Give a concrete number or rule, not "it depends."

I would allow a maximum of 2 corrective retries (3 total model calls) before failing safe. If both providers are exhausted, I would fail safe immediately.

With a per-call invalid-output rate of approximately 8%, the probability of still receiving an invalid response is about 0.64% after 2 calls and 0.05% after 3 calls. A fourth call would reduce it to roughly 0.004%, but that small improvement is not worth the additional cost and latency.

In my evaluation, 2 out of 1,000 cases (0.2%) ended in fail-safe. Most were caused by provider exhaustion, which content retries cannot fix. One additional call costs approximately $0.0004, which is small compared with the time and cost of human review.

When the system fails safe, it should return High rather than Low, so the case is not incorrectly presented as non-urgent. The response includes a recommended step indicating that AI triage failed, the flags needs_review and triage_failed, confidence 0.0, and requires_human_review = True. This makes it clear to the caseworker that manual review is required.

One limitation is that a fail-safe result on a gold-Critical note still counts as a Critical false negative because the current schema does not include an unknown urgency tier. Returning High is safer than returning Low, but it does not completely remove the risk of under-triage.