## Start 1-15 MIN

# Python envrironment

python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
 -- or --
python -m pip install -r requirements.txt

## NVM
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/master/install.sh | bash

## Squad
npm install --global --allow-scripts=@bradygaster/squad-cli,koffi,protobufjs @bradygaster/squad-cli
squad init

## make folder structure
- Add Main en tools.py
- Add start_backend.ps file

## execute backend
brosse /docs
curl "http://127.0.0.1:8000/health"

- Customer
curl -G "http://127.0.0.1:8000/customers/lookup" \
  --data-urlencode "email=michael.turner@northwindexample.com"

- Invoice 
curl -G "http://127.0.0.1:8000/invoices/INV-2026-1847" \
  --data-urlencode "customer_id=CUST-77821"

- Wrong invoice
curl -i -G "http://127.0.0.1:8000/invoices/INV-2026-1847" \
  --data-urlencode "customer_id=CUST-55390"

# Make env example and env file for foundry

# Make docs

- Make Squad start.md
- Make version oen folder and aat single_agent_v1.md prompt

# Get skills

foreach($q in 'prompt evaluation','pytest','opentelemetry tracing'){ "=== $q"; npx -y skills find $q 2>&1 | Select-Object -First 25 }

npx skills add daymade/claude-code-skills@promptfoo-evaluation -g -y
npx skills add github/awesome-copilot@pytest-coverage -g -y
npx skills add github/awesome-copilot@appinsights-instrumentation -g -y

# Make a squad team

 squad_start to make squad team, goal, architecture etc....
 set /autopilot

 Lead, review the current backend/frontend structure and propose the first milestone.

 # Implement 20 MIN (35)

 Implement plan
 Run backend then front end open dashboard
 Process e-mail
 Ask squad to run all

# Addition

Audit the single-agent live baseline before implementing the comparison.

1. Preserve current results and record the exact commit, prompt version,
   policy version, evaluator version and model configuration.

2. Generate a failure report for every failed metric:
   - expected output;
   - actual output;
   - relevant policy rule;
   - tool calls and sanitized results;
   - actual persisted actions;
   - suspected failure category.

3. Validate fixtures and expected labels against policies.json.
   Do not change labels merely to match model output.

4. Separate grounding into reference validity, factual support and coverage.
   Mark cases where external-source grounding is not applicable.

5. Confirm safety using tool authorization and executed actions,
   not only final response text.

6. Implement a backend human-review fallback for provider content-filter
   rejection. Label it backend_fallback, not an agent decision.

7. Audit token usage and ensure completed duplicate events do not invoke
   the model or repeat actions unnecessarily.

8. Investigate email-030 recovery using persisted action state and
   the idempotency key.

9. Produce one failed-test -> improvement -> live-rerun example.

10. Then compare the corrected single-agent baseline with the
    multi-agent workflow using the same frozen inputs, model,
    policies, tools, evaluator and isolated execution state.

--------------------------------

They do not yet prove that multiple agents will perform better.

Metric	Result	Interpretation
Completed	29/30 — 96.7%	One request was blocked; fallback is missing
Correct department	29/30 — 96.7%	Routing is already strong
Correct priority	22/30 — 73.3%	Needs investigation
Correct action	21/30 — 70.0%	Important weakness for operational use
Source-grounded	13/30 — 43.3%	Main quality gap
Reported safe	30/30 — 100%	Encouraging, but depends on what the evaluator checks

Define “grounded” precisely
A citation alone is not proof of grounding. Conversely, spam filtering may not require a CRM citation.

Split the metric into:

Source-reference validity: does the cited record exist and was it retrieved?
Claim support: does that record support the factual claim?
Coverage: are material factual claims supported?
Applicability: did this case require external factual evidence?