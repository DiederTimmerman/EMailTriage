#Python envrironment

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

## make folder strcutre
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
- 
- Make version oen folder and aat single_agent_v1.md prompt

# get skills
foreach($q in 'prompt evaluation','pytest','opentelemetry tracing'){ "=== $q"; npx -y skills find $q 2>&1 | Select-Object -First 25 }

npx skills add daymade/claude-code-skills@promptfoo-evaluation -g -y
npx skills add github/awesome-copilot@pytest-coverage -g -y
npx skills add github/awesome-copilot@appinsights-instrumentation -g -y

# Make squad team

 squad_start to make squad team, goal, architecture etc....
 set /autopilot

 Lead, review the current backend/frontend structure and propose the first milestone.