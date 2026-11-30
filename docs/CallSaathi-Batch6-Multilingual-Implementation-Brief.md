# Extend the tested CallSaathi Batch 6 backend to 30 language scenarios

## Objective

Extend the backend in `CallSaathi-Batch6.zip` using one shared multilingual design. Cover regional scripts, Romanized text, code-switching within a turn, and language changes between turns. Gujarati and Telugu are examples of broader failures. Apply shared fixes across the fixture set.

## Inputs and starting evidence

| Input | Use |
|---|---|
| `CallSaathi-Batch6.zip` | Starting implementation and 73 bundled tests |
| Later live verification report and its captured inputs and responses | Retrieve the three exact baseline caller messages, replay the 30 captured extraction and review responses, and preserve the original fixture expectations |

All 73 bundled tests previously passed on Python 3.12. The three exact English, Hindi, and Hinglish caller messages from the later report also passed when replayed through the Batch 6 API in key-free demo mode. Live Groq execution of the starting ZIP was unverified.

Use the exact caller messages and captured responses from the supplied materials. Record any unavailable transcript or capture as a verification gap. Label synthetic fixtures as controlled tests.

## Compatibility requirements

- Preserve all 27 API operations, existing SQLite records, and compatibility with databases created by Batch 6.
- Preserve key-free demo mode and provider fallback behavior.
- Preserve strict consent, refusal, and withdrawal behavior.
- Preserve the verified English, Hindi, and Hinglish behavior below.
- Preserve task due-time persistence and owner-created reminders. Saving a timed task must leave reminder records unchanged. Verify the owner reminder operation separately.

### Required baseline regression gates

Replay the exact three caller messages from the report through the API in key-free demo mode. Assert the caller name, quantity and unit, task action, task-specific due time, saved evidence, and reminder behavior.

| Fixture | Caller name | Quantity | Required task timing |
|---|---|---|---|
| `en-IN` | Maya Rao | 12 units | Quotation due tomorrow at 10 AM IST |
| `hi-IN` | आशा | २५ यूनिट | Delivery due tomorrow at 6 PM IST. The separate quotation has no due time. |
| `hi-Latn-IN` | Neha | 18 units | Delivery due tomorrow at 6 PM IST. The separate quotation has no due time. |

Use a known call timestamp and the applicable IST date when asserting relative due times. Keep the Hindi quantity’s original wording in evidence while checking the normalized numerical value and unit.

## What the previous report found

A previous build passed 111 offline tests, yet only Urdu fully passed the 30-scenario live report. The other 29 were marked `PARTIAL`. Quantity and quotation checks each failed in 22 scenarios, and caller-name checks failed in 15. The report also recorded 28 `original_span_not_in_citations` failures and 11 `unsupported` semantic-review verdicts. These counts can include errors in the verification runner. Audit the evidence for each result before attributing a cause.

## Implementation requirements

### 1. Keep caller evidence and normalized values separate

- Preserve the exact caller transcript and stable caller-only evidence references. Save original evidence in its exact transcript wording and script.
- Store normalized values separately from the evidence they derive from. Transliteration, translated time phrases, and normalized numbers can be valid even when their normalized string does not appear in the transcript.
- Validate that every citation supports the specific fact being saved. A real caller reference alone is insufficient. Reject invented facts, false citations, and claims originating only from receptionist turns.
- Accept Unicode-equivalent spacing for validation while retaining the source wording. Cover the observed `10 AM` case with a narrow no-break space.
- Handle regional digits and distinguish numeric value from unit. For a provider amount span of `२५ यूनिट` and an original-unit field of `unit`, verify the numeric value and unit against the caller source and retain `२५ यूनिट` as original evidence. Prevent partial numeric matches such as accepting `12` from `123`.

### 2. Extract the caller name itself

- Save the name in its original script. Store any transliteration separately.
- Save `Neha` as the name when the caller says `Mera naam Neha hai.` The full sentence may be retained as evidence.

### 3. Verify actions and deadlines together

- Validate that the caller requested the action and that the cited wording binds the due time to that action. Reject unsupported actions and wrong task associations.
- Preserve a valid quotation request when a separate delivery deadline cannot be assigned to it. A quotation receives a due time only when the caller explicitly gives it one.
- Preserve vague or ambiguous time wording as evidence without inventing a precise timestamp or scheduling a reminder.
- Respect negation and caller corrections when deciding which facts and tasks remain valid.

### 4. Diagnose semantic review and verification independently

- Inspect the extraction response, semantic review verdict, caller evidence, backend validation, saved result, and runner assertion independently. The previous reviewer rejected valid quotation requests and approved incorrect quotation deadlines.
- Test quotation tasks by their actual action and supporting evidence. A free-text label can express a quotation request even when it differs from the literal category `quotation`. Check malformed provider metadata separately from genuinely missing or incorrect actions.
- Compare measurements by parsed number and unit, then verify original evidence independently. Preserve the original expectations for action, value, unit, evidence, due time, and reminder behavior.
- Keep independently verified facts when other fields fail. Clearly report rejected and missing fields. Report recap validity, extraction accuracy, task timing, and reminder creation as distinct outcomes.

### 5. Make provider failures diagnosable

- Record the request stage (extraction, review, or repair) and a safe diagnostic code. Earlier calls hit Groq HTTP 429, and a subsequent English run hit HTTP 400 `json_validate_failed` twice without identifying the failing stage.
- Use bounded, rate-limit-aware retries. Avoid repeating an identical request when it cannot resolve the failure.
- Preserve supported structured output and provider fallback behavior. Report provider request failures separately from backend validation failures and runner mismatches.

## Verification sequence

1. **Baseline before editing.** Run the 73 bundled tests on Python 3.12 and record the command and result.
2. **Captured-response replay before fresh provider calls.** Replay the captured extraction and review responses for all 30 fixtures offline. For each discrepancy, identify the evidence and failing stage. Distinguish provider extraction, semantic review, normalization, evidence validation, task association, and runner expectations. Record missing captures explicitly. Use the same captures after changes to measure what the fixes resolve.
3. **Controlled tests.** Add the three exact baseline API calls as regression gates. Add negative coverage for invented facts, false citations, receptionist-generated claims, negation, caller corrections, ambiguous deadlines, and dates assigned to the wrong task. Exercise strict consent, refusal, and withdrawal. Cover Unicode spacing, regional digits, partial numeric matches, and supported requests with differing metadata labels. Check code-switching and mid-call language changes alongside regional scripts and Romanized text. Verify all 27 API operations are preserved, legacy SQLite records remain readable, and owner-created reminders work independently of task due-time persistence.
4. **Fresh live verification.** Provide a reproducible, rate-limit-aware command and run it when Groq access is available. Record the commands executed, provider and model used, and observed failures. Explicitly mark blocked, unavailable, or untested scenarios. Keep fresh live results separate from controlled and captured-response results.

## Deliverables

1. A complete updated backend ZIP based on `CallSaathi-Batch6.zip`.
2. Reproducible commands and actual results for the original baseline, updated controlled tests, captured-response replay, and fresh live verification. Include remaining failures and gaps.
3. A per-scenario verification matrix with one row for each fixture below. Show controlled, captured-response, and fresh live status separately. For each applicable run, record recap validity, caller name, quantity and unit, action, caller evidence, task-specific due time, and reminder outcome. Include rejected or missing fields, malformed metadata, provider failures by stage and safe code, and other discrepancies. Use explicit statuses such as `PASS`, `PARTIAL`, `FAIL`, or `UNTESTED` with a reason when coverage is incomplete.

## Required fixture set

| # | Language or variant | Fixture ID |
|---:|---|---|
| 1 | English | `en-IN` |
| 2 | Hindi | `hi-IN` |
| 3 | Hinglish | `hi-Latn-IN` |
| 4 | Gujarati | `gu-IN` |
| 5 | Romanized Gujarati | `gu-Latn-IN` |
| 6 | Tamil | `ta-IN` |
| 7 | Telugu | `te-IN` |
| 8 | Malayalam | `ml-IN` |
| 9 | Kannada | `kn-IN` |
| 10 | Punjabi | `pa-IN` |
| 11 | Urdu | `ur-IN` |
| 12 | Marathi | `mr-IN` |
| 13 | Bengali | `bn-IN` |
| 14 | Assamese | `as-IN` |
| 15 | Odia | `or-IN` |
| 16 | Nepali | `ne-IN` |
| 17 | Konkani | `kok-IN` |
| 18 | Maithili | `mai-IN` |
| 19 | Bodo | `brx-IN` |
| 20 | Manipuri (Meitei) | `mni-IN` |
| 21 | Mizo | `lus-IN` |
| 22 | Khasi | `kha-IN` |
| 23 | Garo | `grt-IN` |
| 24 | Kokborok | `trp-IN` |
| 25 | Nagamese | `nag-IN` |
| 26 | Santali | `sat-IN` |
| 27 | Sanskrit | `sa-IN` |
| 28 | Sindhi | `sd-IN` |
| 29 | Kashmiri | `ks-IN` |
| 30 | Dogri | `doi-IN` |
