# Research method

Keep one editable record of the question, datapoints, arguments, and what
remains. The [research record](RESEARCH_RECORD.md) supplies the note tree; the
[research protocol](RESEARCH_PROTOCOL.md) supplies the checks. This method
requires neither assistants nor a particular model of the subject.

## A sudoku and a logical ladder

Treat a large question as a sudoku with hundreds of squares, each one a bounded
question. Fill it only when the constraints force its answer within the stated
scope. Each filled square constrains others; one wrong entry undermines its
dependents. Record dependencies, check each square on its own, and revisit
dependent conclusions when a premise changes. An empty square is useful
information. Nothing is guessed in.

The record is also a debated logical ladder. Participants state each rung in
words, challenge its premises, and calculate or experiment where useful. Climb
only when the rung is secure under its recorded conditions. Empirical certainty
means a justified, bounded conclusion that survived the attacks actually tried;
finite measurements cannot establish universal certainty. Keep the attacks and
conditions beside the verdict.

Anyone may explore, speculate, propose, or challenge at any time. Label leads
and chase them. A working base model helps organize calculations; no participant
must adopt it. An unresolved lead may motivate a test, but it cannot silently
become a premise for a settled conclusion.

## Arrange the record around the question

Preserve the author's central question exactly. An optional layout follows the
subject's timeline. Each actor—a factor or influence—has a note per stage, with
compatible equations and evidence beside it. Ask what changes, what remains,
and what must be measured. A stage describes the subject, not when the
researcher performed the work.

Keep reusable equations in a versioned handbook: words, formula, variables and
units, tests, compatibility, and timeline uses. Articulate it first, then
calculate it as stated. Retain failed forms and reasons when adding versions.
Uriel flags missing words/formula partners; a person must check their meaning.

Tag claims **observed**, **inferred**, or **assumed**, retaining specific evidence
labels. Prefer raw datapoints with provenance and every processing step;
identify imported conclusions. For causal links, record both directions with
their timing, controls, and measured energies. Record why reverse causation is
unsupported rather than invent it. For feedback loops, name the natural
experiment that could separate the directions.

## Close a form without losing the question

The verdict is **solid**, **wrong**, or **conditional**. Solid means the bounded
claim survived every recorded attack. Wrong retains the failed form and the
reason it failed. Conditional names its conditions and the measurement or
calculation that would decide the remainder. **Weak** is work to do, not a
final verdict. These are recorded judgments, separate from Uriel's existing
negative-result classifications and integrity gates.

Every unresolved question stays in the open-issues register with its owner or
carrier, evidence, predicted size, decider, and next mechanism. “Wrong as built”
closes that version only. Name the next mechanism, or explicitly justify
conclusive closure of the whole issue. An issue disappears from the open list
only through a conclusive, scoped closure; its history remains.

A clean negative is a datapoint. Record what was tested, its predicted size,
the test's sensitivity and whether it could have seen the effect, the controls,
and the next mechanism. An insensitive null cannot rule out the prediction.

## Worked example: a synthetic instrument

Suppose the central question is: *Which declared mechanism explains this
synthetic instrument's response?* Use stages **baseline**, **offset test**, and
**gain test**, and actors **input**, **instrument**, and **reference**. Every
number below is invented for this teaching example, not a measurement from a
real device.

Write the response in words: “The output equals a gain times the input, plus a
fixed offset.” Record `instrument.response.v1` as `y = g*x + b`, with `x`, `y`,
and `b` in volts and dimensionless `g`.

| Square | Prediction or observation | Consequence |
|---|---|---|
| Fixed-offset form | `g = 1`, `b = 0.5 V` predicts `y = 0.5 V` at zero input. | Freeze this prediction before the offset test. |
| Synthetic zero-input test | `y = 0.00 V`; declared sensitivity is `0.10 V`; the reference control reproduces zero. | The test could see the predicted offset. Preserve the null and its audit. |
| Verdict on that form | The predicted `0.5 V` offset is absent under these test conditions. | Record **wrong**, with the datapoint and reason. The broader response question remains open. |
| Next mechanism | A gain of `g = 1.05` predicts a `0.50 V` excess at `x = 10 V`. | Create a new lead and freeze its prediction before looking at its test. |
| Synthetic gain test | `y = 10.50 V` with `0.10 V` sensitivity. | This point fits the gain form; fit alone does not uniquely establish its mechanism. |

The scoped statement that the tested fixed-offset form failed can be solid
after the recorded calibration, units, sensitivity, and rival explanations
have been challenged. The gain explanation remains conditional on the
reference calibration and the specified range. Name the next deciding test,
such as an independently calibrated input sweep, and keep that issue open.
Changing either the calibration or the response equation requires reviewing
every conclusion that used it.

## Several voices, one main record

Optionally use the human and several independent assistants from different
providers as equal participants in the argument. Give each voice its own
namespace and lanes. Lanes submit patch files containing owner, verdict, basis,
assumptions, datapoints, and the implication for the central question. One
coordinator reviews and applies them. The author's own text is never rewritten;
additions belong in child notes. Equal say means an argument is considered on
its evidence, not that agreement creates evidence.

Re-derive important results independently with separate code; compare only
after both are recorded. Declare shared inputs and limitations. Where independent
derivations or distinct measurement channels reach the same rung, record them as
explicit parallel `routes` so `uriel record graph` and `uriel record revise` can
distinguish single-route fragile claims from multi-route resilient ones when an
upstream premise changes. Apply symmetric scrutiny (`uriel record zero-trust`) to
imported external conclusions and internal assumptions alike, and calibrate
solid commitments (`uriel calibrate`) against asymmetric false-commitment cost.
Run `uriel next` and `uriel check-before-push` against the same record to find
unfinished work and earlier tests before starting another lane. Exact commands
and fields are in [Research records](RESEARCH_RECORD.md).
