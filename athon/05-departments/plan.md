# 5. Departments and routing policies (5 min)

**Goal:** route to the right team using an approved policy file.

**Squad prompt**
> Update departments and policies: Finance (payments, financial matters), Sales (product questions),
> Customer Service (customers, orders, cases), Repairs (repair cases), HR (job applications), Logistics
> (shipping, returns), IT (web portal), None (spam, newsletters, unrelated). Add routing policies per department.

**Owner:** Backend (`data/policies.json`, prompts).

**Done when**
- `data/policies.json` holds the 8 departments and routing policies ROUTE-011..017.
- Supervisor prompt receives the policy; each decision cites its policy and sources.
