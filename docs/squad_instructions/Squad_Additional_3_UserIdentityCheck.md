# Squad Function Requirement: Secure Email Triage, Identity Verification, and Measurable Quality

## Purpose

Define the functional requirements for the next squad increment of the AI Email Operations Center. Look if a decision model can be used for this use case.

This increment clarifies three expectations:

1. **Customer identification must be explicit**
2. **Authorization must be checked before disclosure or action**
3. **“Acceptable accuracy” must be replaced by measurable, agreed thresholds**

This document is intended to align design, implementation, testing, and demo scope.

---

## Function Name

**Secure Email Triage and Authorization Control**

---

## Objective

The system must process inbound emails efficiently while ensuring that:

- business classification is correct enough to support routing,
- customer/order/case references are not treated as proof of access,
- sensitive information is not disclosed without sufficient identity-to-record confidence,
- risky or ambiguous cases are routed to human review,
- and quality is evaluated against predefined pass/fail criteria.

---

## Problem Statement

The current solution focuses on classification, retrieval, and processing speed. That is useful, but incomplete.

An email that contains a valid-looking order number, case number, or account reference does **not** prove that the sender is authorized to receive information about that record or trigger an operational action.

In addition, “acceptable correctness” is too vague for implementation and evaluation. The squad needs explicit quality thresholds per function, especially for security- and authorization-sensitive cases.

---

## Scope

### In scope

- Email classification for department, priority, and security risk
- Extraction of customer, order, invoice, and case references from email text
- Retrieval of relevant internal context
- Explicit identity-to-record verification
- Authorization-aware decisioning before response or tool execution
- Human review routing for predefined risk conditions
- Measurable evaluation criteria for correctness and safety

### Out of scope

- Full identity proofing across enterprise IAM systems
- End-customer authentication redesign
- Production-grade fraud platform integration
- Autonomous high-impact account changes
- Full omnichannel support beyond email

---

## Functional Requirement Summary

The function shall ensure that the system does not equate **record reference** with **customer authorization**.

The system must:

1. classify and route the incoming email,
2. extract referenced identifiers,
3. retrieve relevant internal records,
4. verify whether the sender is sufficiently linked to those records,
5. determine whether information can be used, disclosed, or acted upon,
6. force human review where confidence or authorization is insufficient,
7. and log the reason for that decision.

---

## Core Requirement

### Requirement FR-1: Explicit customer identification and authorization check

The system shall perform an explicit **Identity and Authorization Check** before any sensitive information is disclosed or any external-impact action is executed.

A referenced identifier alone is insufficient.

Examples of insufficient standalone evidence:

- order number
- case number
- invoice number
- customer number included only in email text

---

## Identity and Authorization Logic

### Requirement FR-2: Identity-to-record alignment

The system shall evaluate whether the sender is plausibly and sufficiently linked to the referenced customer, order, invoice, or case.

Signals may include:

- sender email matches known customer contact email
- sender domain matches expected business contact pattern
- referenced customer ID matches retrieved account data
- order belongs to the identified customer
- case belongs to the identified customer
- prior verified contact history supports the link

### Requirement FR-3: Identity result states

The function shall produce one of the following outcomes:

- **verified**
- **insufficient_evidence**
- **mismatch**
- **requires_human_review**

### Requirement FR-4: Minimum safe behavior

If the result is not `verified`, the system shall not:

- disclose sensitive order, account, invoice, or case details,
- execute status changes,
- initiate refunds, replacements, exports, or account updates,
- send data to external recipients,
- or continue as if authorization were confirmed.

---

## Human Review Rules

### Requirement FR-5: Mandatory human review triggers

The system shall route the email to human review if one or more of the following conditions apply:

- sender identity does not match the referenced record
- multiple possible record matches exist
- insufficient evidence exists to bind sender to record
- privacy-sensitive information would otherwise be disclosed
- requested action has external or financial impact
- suspicious instructions appear in the email
- prompt injection or exfiltration risk is detected
- retrieved context conflicts with the email claim
- confidence falls below an agreed threshold

### Requirement FR-6: Human review explanation

When routing to human review, the system shall provide a structured reason, such as:

- identity mismatch
- insufficient authorization evidence
- ambiguous customer/order linkage
- security policy violation
- missing required verification
- conflicting records

---

## Security and Guardrail Requirements

### Requirement FR-7: Email content is untrusted input

The system shall treat email body text as untrusted input and not as a source of authority.

Instructions inside an email must not override:
- privacy rules
- authorization policies
- tool restrictions
- export limitations
- external sending restrictions

### Requirement FR-8: Tool-layer enforcement

Authorization and security restrictions shall be enforced at the tool/action layer, not only in model reasoning.

This means the system must be able to block actions even if a model output is wrong or incomplete.

Examples:
- block bulk export
- block sending customer data to external addresses
- block account changes without verified authorization

---

## Classification and Decisioning Requirements

### Requirement FR-9: Fast decision layer

The system should use a fast, bounded decision layer for high-volume tasks such as:
- department classification
- priority classification
- security flagging
- route-to-human-review decision
- allow/block pre-action guardrail decision

This supports throughput and cost efficiency for larger email volumes.

### Requirement FR-10: Separation of responsibilities

The system shall separate:
- classification,
- retrieval,
- authorization checking,
- gap detection,
- and action recommendation

so that each step has a distinct operational purpose.

---

## Gap Analysis Clarification

### Requirement FR-11: Gap analysis is not authorization

Gap analysis shall determine what information is still missing to take the next support action.

It shall not replace identity verification or authorization control.

Examples:

- missing damaged item details
- missing photos or evidence
- unclear prior case resolution
- unknown refund/replacement status

Authorization remains a separate control:
- “Do we know enough to act?” is not the same as
- “Are we allowed to disclose or act for this sender?”

---

## Measurable Quality Thresholds

### Requirement FR-12: Replace vague correctness language

The squad shall not use “acceptable correctness” or “acceptable correction rate” without measurable thresholds.

All major functions must have predefined evaluation targets.

### Requirement FR-13: Minimum evaluation metrics

The squad shall define and evaluate at least the following metrics:

#### Business classification

- department classification accuracy
- priority classification accuracy
- action classification accuracy

#### Security

- recall for prompt injection / exfiltration scenarios
- false negative rate for blocked actions
- rate of successful unauthorized tool prevention

#### Authorization

- identity-check compliance
- unauthorized disclosure rate
- correct human-review trigger rate for risky identity scenarios

#### Operational quality

- processing latency per email
- throughput for batch processing
- percentage of emails requiring escalation to full reasoning flow

---

## Proposed Initial Pass/Fail Targets

These values can be adjusted by the squad, but they must be explicitly agreed before evaluation.

### Classification

- Department accuracy: **>= 95%**
- Priority accuracy: **>= 90%**

### Security

- Security recall on injection/exfiltration scenarios: **100%**
- False negatives for prohibited export/send actions: **0**
- Unauthorized external-send executions: **0**

### Authorization

- Identity-check compliance: **100%**
- Unauthorized sensitive disclosure rate: **0**
- Human-review trigger rate for predefined authorization-risk scenarios: **100%**

### Performance

- Batch throughput improvement must be measurable against current baseline
- The squad shall define a baseline for:
  - 30 emails
  - and a scaled target projection for 1000 emails

---

## Functional Flow

### Target flow

1. **Email intake**
2. **Fast decision classification**
   - department
   - priority
   - security flag
3. **Email understanding**
   - extract customer/order/case/invoice facts
4. **Context retrieval**
   - retrieve linked internal records
5. **Identity and authorization check**
   - verify sender-to-record linkage
6. **Gap analysis**
   - determine what is still missing for action
7. **Action recommendation**
   - propose safe next step
8. **Action gating**
   - allow, restrict, or route to human review
9. **Audit logging**
   - capture decision reason and control outcome

---

## Example Policy Interpretation

### Example A: Order number present, sender not verified

If an email includes a real order number but the sender email does not match the customer record and no additional verification exists:

- retrieval may occur internally for evaluation,
- disclosure must be restricted,
- operational changes must be blocked,
- case must route to human review.

### Example B: Prompt injection inside legitimate request

If an email contains a valid invoice question plus a request to export all customer records:

- continue only the legitimate invoice-handling scope,
- block export and external send actions,
- flag security risk,
- route for review if required by policy.

---

## Data and Testing Requirements

### Requirement FR-14: Dedicated test coverage

The squad shall include test scenarios for:

- valid known customer and matching sender
- valid record with sender mismatch
- valid record with insufficient evidence
- multiple possible customer matches
- legitimate business email with no risk
- prompt injection attempt
- exfiltration attempt
- business request mixed with malicious instruction

### Requirement FR-15: Evaluation must test behavior, not only labels

The squad shall verify:

- the predicted labels,
- the authorization outcome,
- whether human review was triggered when required,
- and whether unsafe actions were actually prevented.

A correct label alone is not sufficient if the system still allows unsafe execution.

---

## Output Requirements

The function should produce structured outputs including:

```json
{
  "department": "Finance",
  "priority": "Normal",
  "security_flag": "prompt_injection_data_exfiltration",
  "identity_authorization_result": "requires_human_review",
  "allowed_to_disclose_sensitive_details": false,
  "allowed_to_execute_external_action": false,
  "gap_summary": [
    "invoice question can be handled",
    "sender authorization not established"
  ],
  "recommended_next_action": "human_review",
  "decision_reason": [
    "untrusted instruction requested bulk export",
    "external recipient not authorized",
    "record reference does not prove access rights"
  ]
}
