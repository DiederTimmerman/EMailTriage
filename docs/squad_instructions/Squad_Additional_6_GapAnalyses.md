# update departments

Update department and policies
Finance -> about payments and other financial maters
Sale -> general questions about products
Customer Service => customer, orders, cases
Repairs =>  cases
HR => job appliances
Logistics => sending product retours (orders) ..
IT => web portal ...
None => email is spam or not related (newsletters)  ...

Update routing policies 


# Improve MAF

Update tha MAF framework and remove older variant versions
- No need anymore for single agent email triage or without MAF email triage. The only solution to have is MAF enabled e-mail triage
- Remove single and without MAF variants
- Classification agent classifies e-mail for routing decision without tool calling
- Customer context agent classifies e-mail for routing decision with tool calling
- Run classification agent and customer context agent in parallel
- Supervisor agent will combine output of customer agent and classification agent and make final routing decision

# Squad Function Requirement: Missing Information Handling and Follow-Up Email Workflow

If the supervisor agent has not enough validation that the chosen route is good

## Purpose

Define the functional requirements for handling inbound emails that cannot yet be safely or fully processed because required information is missing, incomplete, unverified, or contradictory.

This function adds operational value to the AI Email Operations Center by ensuring that incomplete customer emails do not stall silently and do not trigger unsafe assumptions. Instead, the system proposes the next step: request the missing information through a human-reviewed follow-up email.

## Function Name

**Gap Analysis and Follow-Up Email Workflow**

---

## Objective

The system must determine whether an inbound email contains enough verified information to take the next support action.

If not, the system must:

1. identify what information is missing or uncertain,
2. explain why processing cannot continue safely,
3. generate a proposed follow-up email to the customer,
4. place that proposed email in an **Outbox** for human review,
5. preserve visibility of the original email in the relevant work queue,
6. and route the case to the appropriate department inbox or status.

---

## Problem Statement

Many inbound customer emails are operationally incomplete.

Examples:
- the sender forgot to include a customer ID,
- the email references a problem but not an order ID,
- the sender mentions damaged goods but not which item was damaged,
- the sender provides identifiers that cannot be matched with sufficient confidence,
- the email mixes a valid request with suspicious or unauthorized instructions.

In these cases, the system should not fail silently, guess, or continue as if the information were sufficient.

The system should instead convert the gap into a concrete next action:
- ask for the missing information,
- require human review before sending,
- and keep routing and ownership clear.

---

## Scope

### In scope

- detection of missing or unverified operational information
- distinction between missing information and authorization failure
- generation of a proposed follow-up email
- outbox workflow for human approval, editing (the email), and sending. persist it outgoingemails.json
- preservation of the original email in inbox/work queue views
- routing of processed items to department inboxes
- structured gap reporting for auditability

### Out of scope

- fully autonomous sending without human approval
- full mailbox product design
- complete CRM or ticketing redesign
- end-customer authentication redesign
- omnichannel flows beyond email

---

## Core Process Summary

The target process is:

1. inbound email arrives
2. system classifies 
3. system extracts facts and retrieves context from tools with customer context agent
4. Supervisor does gap analysis determines whether enough information is available for routing (event human in loop)
5. if not enough information is available (no order id, customer id):
   - generate a follow-up email draft (reply)
   - place the draft in **Outbox**
   - require human review before send
6. preserve the original email in the operational "follow up" queue". 

---

## Functional Requirements

### Requirement FR-1: Explicit gap detection

The system shall determine whether the available information is sufficient to take the next operational action.

Gap analysis shall evaluate:
- missing fields,
- unverified fields,
- wrong ids
- contradictory information,
- unresolved dependencies,
- and conditions requiring human review.

Examples:
- missing customer ID
- missing order ID
- missing damaged item details
- missing supporting evidence such as photos
- unresolved prior case state
- insufficient confidence in sender-to-record linkage

---

### Requirement FR-2: Gap analysis is action-oriented

The system shall not stop at identifying missing information.

It shall also determine the safest next step, such as:
- request additional information from the customer,
- route for human review,
- continue processing,
- or block action due to authorization/security concerns.

---

### Requirement FR-3: Follow-up draft generation

If required information is missing or unresolved, the system shall generate a proposed follow-up email for the customer.

The draft should:
- clearly state what information is missing,
- avoid exposing sensitive information,
- remain professional and concise,
- and request only what is needed for the next step.

Examples:
- request customer ID
- request order number
- request damaged item details
- request photos or supporting evidence
- request clarification on prior contact or case reference

---

### Requirement FR-4: Human approval before send

All generated follow-up emails shall require human review before sending.

A human user must be able to:
- review the proposed message,
- edit the draft,
- approve it,
- or discard it.

The system shall not automatically send the follow-up in this squad increment.

---

### Requirement FR-5: Outbox workflow

The system shall place generated follow-up drafts in an **Outbox** state or queue.

The Outbox item shall include:
- the proposed email,
- the reason the follow-up was generated,
- the detected gap summary,
- and a reference to the original inbound email.

The Outbox should make clear that:
- the message is proposed,
- it has not yet been sent,
- and human approval is required.

In UI the human review must view Customer contact details, the order if available, case history if available

---

### Requirement FR-6: Original email visibility

The system shall preserve visibility of the original inbound email in the operational interface.

A user should be able to see:
- the original email in the inbox or case view,
- the generated outbox item,
- and the relationship between them.

The original email must not disappear simply because a follow-up draft was created.

---

### Requirement FR-7: Inbox and routing clarity

The system shall route items to the appropriate department inbox or work queue after classification.

Examples:
- Finance inbox
- Customer Support inbox
- Order Operations inbox
- Security Review inbox

This routing should make ownership clearer.

However, the system shall distinguish between:
- **mailbox/inbox location**
- and **processing state**

Recommended processing states:
- new
- routed
- awaiting_human_review
- follow_up_draft_ready
- follow_up_sent
- awaiting_customer_response
- resolved
- blocked

This avoids overloading department inboxes as both routing and state tracking.

---

### Requirement FR-8: Missing information vs identity failure

The system shall distinguish between:

#### Missing information
The customer request may be legitimate, but required details are absent.
Example:
- no order ID included
- no customer ID included
- damaged item not specified

#### Identity or authorization failure
The system cannot safely connect the sender to the referenced record.
Example:
- sender email does not match known record
- order exists but ownership is unclear
- multiple possible matches exist

These conditions may lead to similar outcomes, such as human review or follow-up questions, but they must be represented separately in system output.

---

### Requirement FR-9: Gap-driven customer communication

The follow-up email draft shall be based on the gap report.

The system shall ask only for the information needed to proceed.

It shall avoid:
- unnecessary questions,
- speculative statements,
- sensitive detail disclosure,
- or wording that implies the customer is at fault.

---

### Requirement FR-10: Structured gap output

The system shall produce structured gap-analysis output.

Example:

```json
{
  "gap_status": "insufficient_information",
  "confirmed_facts": [
    "issue type: damaged items",
    "customer email received"
  ],
  "missing_information": [
    "customer_id",
    "order_id",
    "damaged_item_details"
  ],
  "unverified_information": [],
  "authorization_status": "insufficient_evidence",
  "recommended_next_action": "prepare_follow_up_email",
  "human_review_required": true
}
```

## Human review

Add support for human review.
So change the left menu and add Triage and departments. So if an inbox e-mail is processed it should be routed to:

- spam (decision marked as spam or prefilter marked as spam)
- unrelevant (pre filtered, none)
- Human review/Queue 
- Logistics
- Finance
- CustomerService
- Repairs
- Outbox (e-mails that have been returned to the cusomer like we need to following info, thanks ....)

## Human review queue

Imlement the Human queue (needs UI)

Human Review (Queue)

Pending review
E-mail: Aanvraag samenwerking
E-Mail body

Reason: Needs follow up
Customer ID: ####
Case ID ####
Order ID ####
Proposed routing: Sales
Confidence 72% Voorgestelde afdeling Sales team

Humen Judgement?
Bijv. De e-mail bevat zowel een commerciële aanvraag als een technische vraag. De juiste afdeling is niet duidelijk.

Human actions
Approve -> send to sales
Reclassify -> change department
Reject -> send to non
Request information -> edit follow up e-mail

Adter action the e-mail will be rerouted

## When route to this queue
Confidence to low decision Agent
Context or Supervisor conclueds Human review 
Missing info (gap analyses)
